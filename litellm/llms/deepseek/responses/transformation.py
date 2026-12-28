from collections.abc import Callable, Iterator, Mapping
from itertools import takewhile
from types import MappingProxyType
from typing import TYPE_CHECKING, Final, Literal, Never, cast

import httpx
from pydantic import TypeAdapter, ValidationError

from litellm._logging import verbose_logger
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
_GENERIC_STREAM_EVENTS: Final = frozenset(("response.reasoning_text.delta", "response.reasoning_text.done"))
_TOOL_LIST: Final = TypeAdapter(list[Mapping[str, object]])
_INPUT_ITEMS: Final = TypeAdapter(list[Mapping[str, object]])
_TOOL_CALL_TYPES: Final = frozenset(
    (
        "function_call",
        "custom_tool_call",
        "tool_search_call",
        "shell_call",
        "computer_call",
        "apply_patch_call",
        "local_shell_call",
    )
)
_TOOL_OUTPUT_TO_CALL_TYPE: Final = MappingProxyType(
    {
        "function_call_output": "function_call",
        "custom_tool_call_output": "custom_tool_call",
        "tool_search_output": "tool_search_call",
        "shell_call_output": "shell_call",
        "computer_call_output": "computer_call",
        "apply_patch_call_output": "apply_patch_call",
        "local_shell_call_output": "local_shell_call",
    }
)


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


def _tool_supported_for_model(tool: Mapping[str, object], model_name: str) -> bool:
    tool_type = tool.get("type")
    if tool_type == "function":
        return True
    if tool_type == "web_search":
        return model_name == "deepseek-v4-pro"
    if tool_type == "tool_search":
        execution = tool.get("execution")
        return model_name == "deepseek-flash" and execution in (None, "client")
    if tool_type == "custom":
        return tool.get("name") == "apply_patch"
    return False


def _tool_label(tool: Mapping[str, object]) -> str:
    tool_type = tool.get("type")
    if tool_type == "custom":
        return f"custom:{tool.get('name')}"
    return str(tool_type)


def _tools_for_model(
    params: Mapping[str, object],
    model: str,
    drop_params: bool,
) -> list[Mapping[str, object]] | None:
    raw_tools: Final = params.get("tools")
    if raw_tools is None:
        return None
    try:
        tools: Final = _TOOL_LIST.validate_python(raw_tools)
    except ValidationError as exc:
        raise UnsupportedParamsError(
            message="DeepSeek Responses tools must be objects",
            status_code=400,
            model=model,
        ) from exc
    model_name: Final = model.strip().rsplit("/", 1)[-1]
    supported: Final = [tool for tool in tools if _tool_supported_for_model(tool, model_name)]
    unsupported: Final = [tool for tool in tools if not _tool_supported_for_model(tool, model_name)]
    if unsupported and not drop_params:
        labels: Final = ", ".join(_tool_label(tool) for tool in unsupported)
        raise UnsupportedParamsError(
            message=f"DeepSeek Responses does not support tools for {model}: {labels}",
            status_code=400,
            model=model,
        )
    if unsupported:
        verbose_logger.warning(
            "DeepSeek Responses: dropping unsupported tools for %s: %s",
            model,
            ", ".join(_tool_label(tool) for tool in unsupported),
        )
    return supported


def _unsupported_tool_controls_to_drop(
    params: Mapping[str, object],
    model: str,
    drop_params: bool,
) -> frozenset[str]:
    dropped: Final = frozenset(
        key
        for key, unsupported in (
            ("parallel_tool_calls", params.get("parallel_tool_calls") is False),
            ("max_tool_calls", params.get("max_tool_calls") is not None),
        )
        if unsupported
    )
    if dropped and not drop_params:
        raise UnsupportedParamsError(
            message=f"DeepSeek Responses cannot honor tool controls {', '.join(sorted(dropped))} for {model}",
            status_code=400,
            model=model,
        )
    if dropped:
        verbose_logger.warning(
            "DeepSeek Responses: dropping ignored tool controls for %s: %s",
            model,
            ", ".join(sorted(dropped)),
        )
    return dropped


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


def _tool_call_id(item: Mapping[str, object]) -> str | None:
    call_id = item.get("call_id")
    return call_id if isinstance(call_id, str) and call_id else None


def _tool_call_key(item: Mapping[str, object]) -> tuple[str, str] | None:
    item_type = item.get("type")
    call_id = _tool_call_id(item)
    return (item_type, call_id) if isinstance(item_type, str) and item_type in _TOOL_CALL_TYPES and call_id else None


def _tool_output_key(item: Mapping[str, object]) -> tuple[str, str] | None:
    item_type = item.get("type")
    call_type = _TOOL_OUTPUT_TO_CALL_TYPE.get(item_type) if isinstance(item_type, str) else None
    call_id = _tool_call_id(item)
    return (call_type, call_id) if call_type is not None and call_id else None


def _is_orphaned_tool_item(item: Mapping[str, object], orphaned_keys: frozenset[tuple[str, str]]) -> bool:
    key = _tool_call_key(item) or _tool_output_key(item)
    return key in orphaned_keys


def _pair_label(key: tuple[str, str]) -> str:
    return f"{key[1]}({key[0]})"


def _present_keys(keys: frozenset[tuple[str, str] | None]) -> frozenset[tuple[str, str]]:
    return frozenset(key for key in keys if key is not None)


def _first_index(
    items: list[Mapping[str, object]],
    key: tuple[str, str],
    key_fn: Callable[[Mapping[str, object]], tuple[str, str] | None],
) -> int:
    return next(index for index, item in enumerate(items) if key_fn(item) == key)


def _is_assistant_message(item: Mapping[str, object]) -> bool:
    return item.get("type") == "message" and item.get("role") == "assistant"


def _reordered_turn(
    items: list[Mapping[str, object]],
    index: int,
) -> tuple[tuple[Mapping[str, object], ...], int] | None:
    calls: Final = tuple(takewhile(lambda item: _tool_call_key(item) is not None, items[index:]))
    if not calls:
        return None
    after_calls: Final = index + len(calls)
    assistant_messages: Final = tuple(takewhile(_is_assistant_message, items[after_calls:]))
    if not assistant_messages:
        return None
    after_messages: Final = after_calls + len(assistant_messages)
    outputs: Final = tuple(takewhile(lambda item: _tool_output_key(item) is not None, items[after_messages:]))
    call_keys: Final = frozenset(_tool_call_key(item) for item in calls)
    output_keys: Final = frozenset(_tool_output_key(item) for item in outputs)
    if not call_keys & output_keys:
        return None
    return (*assistant_messages, *calls), after_messages


def _ordered_tool_history(items: list[Mapping[str, object]]) -> Iterator[Mapping[str, object]]:
    index = 0  # mutable-ok: cursor advances through one validated request history
    while index < len(items):
        turn = _reordered_turn(items, index)
        if turn is not None:
            yield from turn[0]
            index = turn[1]
            continue
        yield items[index]
        index += 1


def _without_orphaned_tool_items(
    input_value: str | ResponseInputParam,
    model: str,
) -> str | ResponseInputParam | list[Mapping[str, object]]:
    if isinstance(input_value, str):
        return input_value
    try:
        validated_items: Final = _INPUT_ITEMS.validate_python(input_value)
    except ValidationError:
        return input_value
    items: Final = list(_ordered_tool_history(validated_items))
    raw_call_keys: Final = frozenset(_tool_call_key(item) for item in items)
    raw_output_keys: Final = frozenset(_tool_output_key(item) for item in items)
    call_keys: Final = _present_keys(raw_call_keys)
    output_keys: Final = _present_keys(raw_output_keys)
    missing_outputs: Final = call_keys - output_keys
    missing_calls: Final = output_keys - call_keys
    orphaned_keys: Final = missing_outputs | missing_calls
    valid_keys: Final = call_keys & output_keys
    call_indices: Final = frozenset(index for index, item in enumerate(items) if _tool_call_key(item) is not None)
    output_indices: Final = frozenset(index for index, item in enumerate(items) if _tool_output_key(item) is not None)
    first_call_indices: Final = frozenset(_first_index(items, key, _tool_call_key) for key in valid_keys)
    first_output_indices: Final = frozenset(_first_index(items, key, _tool_output_key) for key in valid_keys)
    duplicate_indices: Final = (call_indices - first_call_indices) | (output_indices - first_output_indices)
    if not orphaned_keys and not duplicate_indices:
        return items
    verbose_logger.warning(
        "DeepSeek Responses: normalized tool history for %s: missing outputs=%s missing calls=%s duplicates=%s",
        model,
        sorted(_pair_label(key) for key in missing_outputs),
        sorted(_pair_label(key) for key in missing_calls),
        len(duplicate_indices),
    )
    return [
        item
        for index, item in enumerate(items)
        if index not in duplicate_indices and not _is_orphaned_tool_item(item, orphaned_keys)
    ]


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
        tools: Final = _tools_for_model(params, model, drop_params)
        dropped_controls: Final = _unsupported_tool_controls_to_drop(params, model, drop_params)
        _reject_or_drop_unsupported_params(params, model, drop_params)
        mapped: Final = {
            key: value
            for key, value in params.items()
            if key in _SUPPORTED_PARAM_SET and value is not None and key not in dropped_controls
        }
        return mapped if tools is None else {**mapped, "tools": tools}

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
        sanitized_input: Final = _without_orphaned_tool_items(input, model)
        return {
            **response_api_optional_request_params,
            "model": model,
            "input": sanitized_input,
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
