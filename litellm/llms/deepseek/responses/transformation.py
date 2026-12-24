from collections.abc import Mapping
from typing import TYPE_CHECKING, Final, Literal, Never, cast

import httpx
from pydantic import TypeAdapter, ValidationError

from litellm.exceptions import AuthenticationError, UnsupportedParamsError
from litellm.litellm_core_utils.url_utils import ensure_api_route
from litellm.llms.openai.responses.transformation import OpenAIResponsesAPIConfig
from litellm.secret_managers.main import get_secret_str
from litellm.types.llms.openai import (
    GenericEvent,
    ResponseInputParam,
    ResponsesAPIOptionalRequestParams,
    ResponsesAPIStreamingResponse,
)
from litellm.types.router import GenericLiteLLMParams
from litellm.types.utils import LlmProviders

if TYPE_CHECKING:
    from litellm.litellm_core_utils.litellm_logging import Logging

_DEFAULT_API_BASE: Final = "https://api.deepseek.com"
_NATIVE_RESPONSES_MODELS: Final = frozenset(("deepseek-flash", "deepseek-v4-pro"))
_TRANSPORT_PARAMS: Final = ("extra_headers", "extra_query", "extra_body", "timeout")
_SUPPORTED_PARAMS: Final = (
    "model",
    "input",
    "instructions",
    "stream",
    "temperature",
    "top_p",
    "max_output_tokens",
    "top_logprobs",
    "tools",
    "tool_choice",
    "reasoning",
    "text",
    "user",
    "parallel_tool_calls",
    "max_tool_calls",
    *_TRANSPORT_PARAMS,
)
_SUPPORTED_PARAM_SET: Final = frozenset(_SUPPORTED_PARAMS)
_ALWAYS_REJECTED_PARAMS: Final = frozenset(("previous_response_id", "conversation", "prompt"))
_TRUE_ONLY_UNSUPPORTED_PARAMS: Final = frozenset(("store", "background"))
_NOOP_UNSUPPORTED_PARAMS: Final = frozenset(("store", "background", "truncation"))
_ALLOWED_TOOL_TYPES: Final = frozenset(("function", "custom", "tool_search", "web_search"))
_GENERIC_STREAM_EVENTS: Final = frozenset(("response.reasoning_text.delta", "response.reasoning_text.done"))
_TOOL_LIST: Final = TypeAdapter(list[Mapping[str, object]])


def _unsupported_message(operation: str) -> str:
    return f"DeepSeek Responses API is stateless and does not support {operation}"


def _raise_unsupported(operation: str) -> Never:
    raise UnsupportedParamsError(message=_unsupported_message(operation), status_code=400)


def _reject_unsupported_state(params: Mapping[str, object], model: str) -> None:
    invalid_truncation: Final = params.get("truncation") not in (None, "disabled")
    rejected: Final = {
        key: params[key]
        for key in (*_ALWAYS_REJECTED_PARAMS, *_TRUE_ONLY_UNSUPPORTED_PARAMS)
        if key in params
        and params[key] is not None
        and (key not in _TRUE_ONLY_UNSUPPORTED_PARAMS or params[key] is not False)
    } | ({"truncation": params["truncation"]} if invalid_truncation else {})
    if rejected:
        fields: Final = ", ".join(sorted(rejected))
        raise UnsupportedParamsError(
            message=f"DeepSeek native Responses API cannot preserve the semantics of: {fields} for model={model}",
            status_code=400,
        )


def _validate_tools(params: Mapping[str, object], model: str) -> None:
    raw_tools: Final = params.get("tools")
    if raw_tools is None:
        return
    try:
        tools: Final = _TOOL_LIST.validate_python(raw_tools)
    except ValidationError as exc:
        raise UnsupportedParamsError(
            message="DeepSeek Responses tools must be objects",
            status_code=400,
            model=model,
        ) from exc
    model_name: Final = model.strip().rsplit("/", 1)[-1]
    for tool in tools:
        tool_type = tool.get("type")
        if tool_type not in _ALLOWED_TOOL_TYPES:
            raise UnsupportedParamsError(
                message=f"DeepSeek Responses does not support tool type: {tool_type!r}",
                status_code=400,
                model=model,
            )
        if tool_type == "web_search" and model_name != "deepseek-v4-pro":
            raise UnsupportedParamsError(
                message="DeepSeek web_search is supported only by deepseek-v4-pro",
                status_code=400,
                model=model,
            )
        if tool_type == "tool_search":
            execution = tool.get("execution")
            if model_name != "deepseek-flash" or (execution is not None and execution != "client"):
                raise UnsupportedParamsError(
                    message="DeepSeek tool_search requires deepseek-flash with client execution",
                    status_code=400,
                    model=model,
                )
        if tool_type == "custom" and tool.get("name") != "apply_patch":
            raise UnsupportedParamsError(
                message="DeepSeek custom tools support only apply_patch",
                status_code=400,
                model=model,
            )


def _validate_unsupported_tool_controls(params: Mapping[str, object], model: str) -> None:
    if params.get("parallel_tool_calls") is False or params.get("max_tool_calls") is not None:
        raise UnsupportedParamsError(
            message="DeepSeek always enables parallel tool calls and ignores max_tool_calls",
            status_code=400,
            model=model,
        )


def _reject_or_drop_unsupported_params(
    params: Mapping[str, object],
    model: str,
    drop_params: bool,
) -> None:
    unsupported: Final = {
        key
        for key, value in params.items()
        if key not in _SUPPORTED_PARAM_SET and key not in _NOOP_UNSUPPORTED_PARAMS and value is not None
    }
    if not unsupported:
        return
    if not drop_params:
        fields: Final = ", ".join(sorted(unsupported))
        raise UnsupportedParamsError(
            message=f"DeepSeek Responses API does not support parameters: {fields} for model={model}",
            status_code=400,
        )


class DeepSeekResponsesAPIConfig(OpenAIResponsesAPIConfig):
    @property
    def custom_llm_provider(self) -> LlmProviders:
        return LlmProviders.DEEPSEEK

    @staticmethod
    def supports_model(model: str, api_base: str | None = None) -> bool:
        if api_base is not None and "/anthropic" in api_base.rstrip("/").lower():
            return False
        return model.strip().rsplit("/", 1)[-1] in _NATIVE_RESPONSES_MODELS

    def requires_deployment_opt_in(self) -> bool:
        return True

    def stores_conversation(self) -> bool:
        return False

    def supports_native_file_search(self) -> bool:
        return False

    def supports_native_websocket(self) -> bool:
        return False

    def get_supported_openai_params(self, model: str) -> list[str]:  # mutable-ok: inherited API requires a list
        return list(_SUPPORTED_PARAMS)

    def map_openai_params(
        self,
        response_api_optional_params: ResponsesAPIOptionalRequestParams,
        model: str,
        drop_params: bool,
    ) -> dict[str, object]:
        params: Final[Mapping[str, object]] = response_api_optional_params
        _reject_unsupported_state(params, model)
        _validate_tools(params, model)
        _validate_unsupported_tool_controls(params, model)
        _reject_or_drop_unsupported_params(params, model, drop_params)
        return {key: value for key, value in params.items() if key in _SUPPORTED_PARAM_SET and value is not None}

    def validate_environment(
        self,
        headers: dict[str, str],
        model: str,
        litellm_params: GenericLiteLLMParams | None,
    ) -> dict[str, str]:
        api_key: Final = (litellm_params.api_key if litellm_params is not None else None) or get_secret_str(
            "DEEPSEEK_API_KEY"
        )
        if api_key is None:
            raise AuthenticationError(
                message="Set DEEPSEEK_API_KEY or pass api_key",
                llm_provider=self.custom_llm_provider.value,
                model=model,
            )
        return {
            **headers,
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        }

    def get_complete_url(self, api_base: str | None, litellm_params: Mapping[str, object]) -> str:
        configured_api_base: Final = api_base or get_secret_str("DEEPSEEK_API_BASE")
        resolved_api_base: Final = (
            _DEFAULT_API_BASE
            if configured_api_base is None or configured_api_base.rstrip("/") == f"{_DEFAULT_API_BASE}/beta"
            else configured_api_base
        )
        return ensure_api_route(resolved_api_base, "responses")

    def transform_responses_api_request(
        self,
        model: str,
        input: str | ResponseInputParam,
        response_api_optional_request_params: Mapping[str, object],
        litellm_params: GenericLiteLLMParams,
        headers: Mapping[str, object],
    ) -> dict[str, object]:
        return {
            **response_api_optional_request_params,
            "model": model,
            "input": input,
        }

    def transform_streaming_response(
        self,
        model: str,
        parsed_chunk: dict[str, object],
        logging_obj: "Logging",
    ) -> ResponsesAPIStreamingResponse:
        event_type: Final = str(parsed_chunk.get("type"))
        if event_type in _GENERIC_STREAM_EVENTS:
            return GenericEvent.model_validate(parsed_chunk)
        event_model: Final = self.get_event_model_class(event_type)
        try:
            return cast(ResponsesAPIStreamingResponse, event_model.model_validate(parsed_chunk))
        except ValidationError:
            return GenericEvent.model_validate(parsed_chunk)

    def transform_delete_response_api_request(
        self,
        response_id: str,
        api_base: str,
        litellm_params: GenericLiteLLMParams,
        headers: Mapping[str, object],
    ) -> Never:
        return _raise_unsupported("deleting responses")

    def transform_delete_response_api_response(
        self,
        raw_response: httpx.Response,
        logging_obj: "Logging",
    ) -> Never:
        return _raise_unsupported("deleting responses")

    def transform_get_response_api_request(
        self,
        response_id: str,
        api_base: str,
        litellm_params: GenericLiteLLMParams,
        headers: Mapping[str, object],
    ) -> Never:
        return _raise_unsupported("retrieving stored responses")

    def transform_get_response_api_response(
        self,
        raw_response: httpx.Response,
        logging_obj: "Logging",
    ) -> Never:
        return _raise_unsupported("retrieving stored responses")

    def transform_list_input_items_request(
        self,
        response_id: str,
        api_base: str,
        litellm_params: GenericLiteLLMParams,
        headers: Mapping[str, object],
        after: str | None = None,
        before: str | None = None,
        include: list[str] | None = None,
        limit: int = 20,
        order: Literal["asc", "desc"] = "desc",
    ) -> Never:
        return _raise_unsupported("listing stored response input items")

    def transform_list_input_items_response(
        self,
        raw_response: httpx.Response,
        logging_obj: "Logging",
    ) -> Never:
        return _raise_unsupported("listing stored response input items")

    def transform_cancel_response_api_request(
        self,
        response_id: str,
        api_base: str,
        litellm_params: GenericLiteLLMParams,
        headers: Mapping[str, object],
    ) -> Never:
        return _raise_unsupported("cancelling responses")

    def transform_cancel_response_api_response(
        self,
        raw_response: httpx.Response,
        logging_obj: "Logging",
    ) -> Never:
        return _raise_unsupported("cancelling responses")

    def transform_compact_response_api_request(
        self,
        model: str,
        input: str | ResponseInputParam,
        response_api_optional_request_params: Mapping[str, object],
        api_base: str,
        litellm_params: GenericLiteLLMParams,
        headers: Mapping[str, object],
    ) -> Never:
        return _raise_unsupported("compacting responses")

    def transform_compact_response_api_response(
        self,
        raw_response: httpx.Response,
        logging_obj: "Logging",
    ) -> Never:
        return _raise_unsupported("compacting responses")
