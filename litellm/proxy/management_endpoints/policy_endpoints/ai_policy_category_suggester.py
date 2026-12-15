from collections.abc import Awaitable, Mapping, Sequence
from typing import Final, Protocol, cast

from pydantic import ConfigDict, TypeAdapter, ValidationError

import litellm
from litellm._logging import verbose_proxy_logger
from litellm.constants import DEFAULT_COMPETITOR_DISCOVERY_MODEL
from litellm.litellm_core_utils.streaming_handler import CustomStreamWrapper
from litellm.proxy._types import ProxyErrorTypes, ProxyException
from litellm.types.llms.base import LiteLLMBaseModel
from litellm.types.llms.openai import AllMessageValues
from litellm.types.proxy.policy_engine.template_types import PolicyTemplateCategorySuggestion
from litellm.types.utils import ChatCompletionMessageToolCall, ModelResponse

MAX_SUGGESTED_TEMPLATE_CATEGORIES: Final = 3

SUGGEST_TEMPLATE_CATEGORIES_TOOL: Final = {
    "type": "function",
    "function": {
        "name": "suggest_template_categories",
        "description": "Recommend categories for a security policy template",
        "parameters": {
            "type": "object",
            "properties": {
                "categories": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "One to three category names",
                },
                "reason": {
                    "type": "string",
                    "description": "Brief explanation for the recommended categories",
                },
            },
            "required": ["categories", "reason"],
        },
    },
}


class _CategoryToolArguments(LiteLLMBaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    categories: tuple[str, ...]
    reason: str = ""


class _FunctionPayload(Protocol):
    @property
    def arguments(self) -> str: ...


class _CompletionProtocol(Protocol):
    def __call__(
        self,
        *,
        model: str,
        messages: list[AllMessageValues],
        tools: Sequence[Mapping[str, object]],
        tool_choice: Mapping[str, object],
        temperature: float,
        drop_params: bool,
    ) -> Awaitable[ModelResponse | CustomStreamWrapper]: ...


_CATEGORY_TOOL_ARGUMENTS: Final = TypeAdapter(_CategoryToolArguments)


def _invalid_suggestion(detail: str) -> ProxyException:
    return ProxyException(
        message=f"AI category suggestion returned an invalid response: {detail}",
        type=ProxyErrorTypes.internal_server_error.value,
        param=None,
        code=502,
    )


def _parse_tool_arguments(arguments: str) -> tuple[tuple[str, ...], str]:
    try:
        parsed: Final = _CATEGORY_TOOL_ARGUMENTS.validate_json(arguments)
    except ValidationError as error:
        raise _invalid_suggestion("invalid tool arguments") from error
    return parsed.categories, parsed.reason


async def _complete_with_category_tool(
    *,
    model: str,
    messages: list[AllMessageValues],
) -> ModelResponse:
    from litellm.proxy.proxy_server import llm_router

    completion: Final[_CompletionProtocol] = cast(
        _CompletionProtocol,
        llm_router.acompletion if llm_router is not None else litellm.acompletion,  # pyright: ignore[reportUnknownMemberType]  # Router forwards untyped provider kwargs
    )
    raw_response: Final = await completion(
        model=model,
        messages=messages,
        tools=[SUGGEST_TEMPLATE_CATEGORIES_TOOL],
        tool_choice={"type": "function", "function": {"name": "suggest_template_categories"}},
        temperature=0.1,
        drop_params=True,
    )
    if isinstance(raw_response, CustomStreamWrapper):
        raise _invalid_suggestion("streaming responses are not supported")
    return raw_response


def _normalize_suggested_categories(
    raw_categories: Sequence[str],
    existing_categories: Sequence[str],
) -> tuple[tuple[str, ...], tuple[str, ...], tuple[str, ...]]:
    existing_by_casefold: Final = {
        category.casefold(): category for category in existing_categories if category.strip()
    }
    cleaned: Final = tuple(value.strip() for value in raw_categories if value.strip())
    canonical: Final = tuple(existing_by_casefold.get(value.casefold(), value) for value in cleaned)
    unique_by_casefold: Final = {value.casefold(): value for value in canonical}
    categories: Final = tuple(unique_by_casefold.values())[:MAX_SUGGESTED_TEMPLATE_CATEGORIES]
    reused: Final = tuple(category for category in categories if category.casefold() in existing_by_casefold)
    new: Final = tuple(category for category in categories if category.casefold() not in existing_by_casefold)
    return categories, reused, new


class AiPolicyCategorySuggester:
    """Recommends policy template categories with an existing proxy model."""

    async def suggest(
        self,
        *,
        template_name: str,
        description: str | None,
        example_sentences: tuple[str, ...],
        guardrails: tuple[str, ...],
        existing_categories: tuple[str, ...],
        model: str | None = None,
    ) -> PolicyTemplateCategorySuggestion:
        selected_model: Final = model or DEFAULT_COMPETITOR_DISCOVERY_MODEL
        messages: Final[list[AllMessageValues]] = [
            {"role": "system", "content": self._build_system_prompt(existing_categories)},
            {
                "role": "user",
                "content": self._build_user_prompt(
                    template_name=template_name,
                    description=description,
                    example_sentences=example_sentences,
                    guardrails=guardrails,
                ),
            },
        ]

        try:
            response: Final = await _complete_with_category_tool(model=selected_model, messages=messages)
        except ProxyException:
            raise
        except Exception as error:
            verbose_proxy_logger.error("AI policy template category suggestion failed: %s", error)
            raise ProxyException(
                message=f"AI category suggestion failed: {error}",
                type=ProxyErrorTypes.internal_server_error.value,
                param="model",
                code=502,
            ) from error

        if not response.choices:
            raise _invalid_suggestion("the model returned no choices")
        tool_calls: Final = response.choices[0].message.tool_calls
        if not tool_calls:
            raise _invalid_suggestion("the model did not call suggest_template_categories")

        first_call: Final = tool_calls[0]
        if not isinstance(first_call, ChatCompletionMessageToolCall):
            raise _invalid_suggestion("the model did not return a function tool call")
        function: Final[_FunctionPayload] = cast(
            _FunctionPayload,
            first_call.function,  # pyright: ignore[reportAttributeAccessIssue]  # LiteLLM attaches function dynamically
        )
        raw_categories, reason = _parse_tool_arguments(function.arguments)
        categories, reused_categories, new_categories = _normalize_suggested_categories(
            raw_categories,
            existing_categories,
        )
        if not categories:
            raise _invalid_suggestion("no category names were provided")

        return PolicyTemplateCategorySuggestion(
            categories=categories,
            reused_categories=reused_categories,
            new_categories=new_categories,
            reason=reason,
        )

    def _build_system_prompt(self, existing_categories: tuple[str, ...]) -> str:
        existing_lines: Final = "\n".join(f"- {category}" for category in existing_categories) or "(none yet)"
        return (
            "You classify security policy templates into categories. "
            "The administrator will review your suggestion before saving.\n"
            f"Existing categories:\n{existing_lines}\n\n"
            "Rules:\n"
            "1. Reuse an exact existing category name whenever one fits the template.\n"
            "2. Only suggest a new category when no existing category is a good fit.\n"
            "3. Return 1 to 3 categories in total.\n"
            "4. Do not create near-duplicates of existing categories.\n"
            "5. Keep category names short. Write new category names in the same language as the template name and description.\n"
            "Use the suggest_template_categories tool to return the categories and a brief reason."
        )

    def _build_user_prompt(
        self,
        *,
        template_name: str,
        description: str | None,
        example_sentences: tuple[str, ...],
        guardrails: tuple[str, ...],
    ) -> str:
        description_section: Final = f"Description: {description}" if description else None
        examples_section: Final = (
            "Example prompts:\n" + "\n".join(f"- {sentence}" for sentence in example_sentences)
            if example_sentences
            else None
        )
        guardrails_section: Final = f"Guardrails: {', '.join(guardrails)}" if guardrails else None
        optional_sections: Final = tuple(
            section for section in (description_section, examples_section, guardrails_section) if section is not None
        )
        return "\n\n".join((f"Template name: {template_name}", *optional_sections))
