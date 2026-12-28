from collections.abc import Callable, Mapping
from datetime import datetime, timezone
from types import MappingProxyType
from typing import Final, cast

import httpx
import pytest

from litellm.exceptions import UnsupportedParamsError
from litellm.litellm_core_utils.litellm_logging import Logging
from litellm.llms.deepseek.responses.transformation import DeepSeekResponsesAPIConfig
from litellm.llms.openai.responses.transformation import OpenAIResponsesAPIConfig
from litellm.types.llms.openai import GenericEvent, ResponseInputParam, ResponsesAPIOptionalRequestParams
from litellm.types.router import GenericLiteLLMParams
from litellm.utils import ProviderConfigManager

_SUPPORTED_RESPONSE_PARAMS: Final = frozenset(
    (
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
        "extra_headers",
        "extra_query",
        "extra_body",
        "timeout",
    )
)


def _logging_obj() -> Logging:
    return Logging(
        model="deepseek/deepseek-flash",
        messages=[],
        stream=False,
        call_type="responses",
        start_time=datetime.fromtimestamp(1700000000, timezone.utc),
        litellm_call_id="deepseek-responses-test",
        function_id="deepseek-responses-test",
    )


def _params(values: Mapping[str, object]) -> ResponsesAPIOptionalRequestParams:
    return cast(ResponsesAPIOptionalRequestParams, dict(values))


@pytest.mark.parametrize(
    "model",
    (
        "deepseek-flash",
        "deepseek/deepseek-flash",
        "deepseek-v4-pro",
        "deepseek/deepseek-v4-pro",
    ),
)
def test_provider_registry_selects_native_config_only_for_official_models(model: str) -> None:
    config = ProviderConfigManager.get_provider_responses_api_config(
        provider="deepseek",
        model=model,
        model_info={"supported_endpoints": ["/v1/responses"]},
    )

    assert isinstance(config, DeepSeekResponsesAPIConfig)
    assert config.custom_llm_provider.value == "deepseek"


def test_provider_registry_requires_deployment_opt_in() -> None:
    config = ProviderConfigManager.get_provider_responses_api_config(provider="deepseek", model="deepseek-flash")

    assert config is None


def test_provider_registry_keeps_the_anthropic_endpoint_off_the_responses_route() -> None:
    config = ProviderConfigManager.get_provider_responses_api_config(
        provider="deepseek",
        model="deepseek-flash",
        api_base="https://api.deepseek.com/anthropic",
        model_info={"supported_endpoints": ["/v1/responses"]},
    )

    assert config is None


@pytest.mark.parametrize(
    "model",
    (
        "deepseek-chat",
        "deepseek-reasoner",
        "deepseek-v4-flash-vision-exp",
        "deepseek/deepseek-v3.2",
    ),
)
def test_provider_registry_keeps_other_deepseek_models_on_existing_route(model: str) -> None:
    config = ProviderConfigManager.get_provider_responses_api_config(
        provider="deepseek",
        model=model,
        model_info={"supported_endpoints": ["/v1/responses"]},
    )

    assert config is None


def test_native_capabilities_are_separate_from_existing_provider_defaults() -> None:
    deepseek = DeepSeekResponsesAPIConfig()
    openai = OpenAIResponsesAPIConfig()

    assert deepseek.requires_deployment_opt_in() is True
    assert deepseek.stores_conversation() is False
    assert deepseek.supports_native_file_search() is False
    assert deepseek.supports_native_websocket() is False
    assert openai.requires_deployment_opt_in() is False
    assert openai.stores_conversation() is True


def test_official_endpoint_and_deepseek_bearer_auth(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DEEPSEEK_API_BASE", raising=False)
    config = DeepSeekResponsesAPIConfig()

    assert config.get_complete_url(None, {}) == "https://api.deepseek.com/responses"
    assert config.get_complete_url("https://api.deepseek.com/beta/", {}) == "https://api.deepseek.com/responses"
    assert config.get_complete_url("https://proxy.example/v1", {}) == "https://proxy.example/v1/responses"
    assert config.validate_environment(
        {"X-Trace": "trace-1"},
        model="deepseek-flash",
        litellm_params=GenericLiteLLMParams(api_key="deepseek-test-key"),
    ) == {
        "X-Trace": "trace-1",
        "Authorization": "Bearer deepseek-test-key",
        "Content-Type": "application/json",
    }


def test_supported_params_match_the_documented_deepseek_subset() -> None:
    config = DeepSeekResponsesAPIConfig()

    assert frozenset(config.get_supported_openai_params("deepseek-flash")) == _SUPPORTED_RESPONSE_PARAMS


@pytest.mark.parametrize(
    "params",
    (
        {"previous_response_id": "resp_previous"},
        {"conversation": "conv_1"},
        {"store": True},
        {"background": True},
        {"truncation": "auto"},
        {"prompt": {"id": "prompt_1"}},
    ),
)
def test_correctness_affecting_state_is_rejected_even_when_drop_params_is_enabled(params: dict[str, object]) -> None:
    config = DeepSeekResponsesAPIConfig()

    with pytest.raises(UnsupportedParamsError):
        config.map_openai_params(_params(params), model="deepseek-flash", drop_params=True)


def test_benign_unsupported_fields_are_dropped_without_losing_supported_semantics() -> None:
    config = DeepSeekResponsesAPIConfig()
    params: Final = {
        "instructions": "Be precise",
        "reasoning": {"effort": "high"},
        "parallel_tool_calls": True,
        "metadata": {"trace": "trace-1"},
        "store": False,
        "background": False,
        "truncation": "disabled",
        "include": ["reasoning.encrypted_content"],
    }

    mapped = config.map_openai_params(_params(params), model="deepseek-flash", drop_params=True)

    assert mapped == {
        "instructions": "Be precise",
        "reasoning": {"effort": "high"},
        "parallel_tool_calls": True,
    }


@pytest.mark.parametrize(
    ("model", "tool"),
    (
        ("deepseek-flash", {"type": "web_search"}),
        ("deepseek-v4-pro", {"type": "tool_search", "execution": "client"}),
        ("deepseek-flash", {"type": "tool_search", "execution": "server"}),
        ("deepseek-flash", {"type": "custom", "name": "not_apply_patch"}),
    ),
)
def test_model_specific_unsupported_tools_are_dropped_under_drop_params(model: str, tool: dict[str, object]) -> None:
    mapped = DeepSeekResponsesAPIConfig().map_openai_params(
        _params({"tools": [tool]}),
        model=model,
        drop_params=True,
    )

    assert mapped["tools"] == []


def test_model_specific_unsupported_tools_are_rejected_without_drop_params() -> None:
    with pytest.raises(UnsupportedParamsError):
        DeepSeekResponsesAPIConfig().map_openai_params(
            _params({"tools": [{"type": "custom", "name": "not_apply_patch"}]}),
            model="deepseek-flash",
            drop_params=False,
        )


@pytest.mark.parametrize(
    "tool",
    (
        {"type": "file_search"},
        {"type": "code_interpreter"},
        {"type": "computer_use"},
        {"type": "mcp", "server_label": "example"},
        {"type": "namespace", "name": "plugin"},
        {"name": "missing_type"},
    ),
)
def test_unsupported_tool_types_are_dropped_under_drop_params(tool: dict[str, object]) -> None:
    mapped = DeepSeekResponsesAPIConfig().map_openai_params(
        _params({"tools": [tool]}),
        model="deepseek-flash",
        drop_params=True,
    )

    assert mapped["tools"] == []


@pytest.mark.parametrize(
    "params",
    (
        {"parallel_tool_calls": False},
        {"max_tool_calls": 3},
    ),
)
def test_ignored_tool_controls_are_dropped_under_drop_params(
    params: dict[str, object],
) -> None:
    mapped = DeepSeekResponsesAPIConfig().map_openai_params(
        _params(params),
        model="deepseek-flash",
        drop_params=True,
    )

    assert mapped == {}


def test_ignored_tool_controls_are_rejected_without_drop_params() -> None:
    with pytest.raises(UnsupportedParamsError):
        DeepSeekResponsesAPIConfig().map_openai_params(
            _params({"parallel_tool_calls": False}),
            model="deepseek-flash",
            drop_params=False,
        )


@pytest.mark.parametrize(
    ("model", "tool"),
    (
        ("deepseek-v4-pro", {"type": "web_search"}),
        ("deepseek-flash", {"type": "tool_search", "execution": "client"}),
        ("deepseek-flash", {"type": "custom", "name": "apply_patch"}),
        ("deepseek-flash", {"type": "function", "name": "read_file"}),
    ),
)
def test_deepseek_supported_tools_remain_forwarded(model: str, tool: dict[str, object]) -> None:
    mapped = DeepSeekResponsesAPIConfig().map_openai_params(
        _params({"tools": [tool]}),
        model=model,
        drop_params=True,
    )

    assert mapped["tools"] == [tool]


def test_unsupported_custom_tools_are_filtered_without_dropping_supported_tools() -> None:
    function_tool: Final[dict[str, object]] = {"type": "function", "name": "read_file"}
    custom_tool: Final[dict[str, object]] = {"type": "custom", "name": "browser"}

    mapped = DeepSeekResponsesAPIConfig().map_openai_params(
        _params({"tools": [function_tool, custom_tool, {"type": "custom", "name": "apply_patch"}]}),
        model="deepseek-flash",
        drop_params=True,
    )

    assert mapped["tools"] == [function_tool, {"type": "custom", "name": "apply_patch"}]


def test_benign_unsupported_fields_fail_when_drop_params_is_disabled() -> None:
    config = DeepSeekResponsesAPIConfig()

    with pytest.raises(UnsupportedParamsError):
        config.map_openai_params(
            _params({"metadata": {"trace": "trace-1"}}),
            model="deepseek-flash",
            drop_params=False,
        )


def test_request_forwarding_preserves_phase_and_unknown_fields() -> None:
    config = DeepSeekResponsesAPIConfig()
    input_items: Final = cast(
        ResponseInputParam,
        [
            {
                "type": "message",
                "role": "assistant",
                "phase": "commentary",
                "content": "Checking the result",
                "deepseek_extension": {"trace": "trace-1"},
            }
        ],
    )
    optional_params: Final = {
        "instructions": "Be precise",
        "deepseek_extension": {"request": "trace-2"},
    }

    request = config.transform_responses_api_request(
        model="deepseek/deepseek-flash",
        input=input_items,
        response_api_optional_request_params=optional_params,
        litellm_params=GenericLiteLLMParams(),
        headers={},
    )

    assert request["model"] == "deepseek/deepseek-flash"
    assert request["input"] == input_items
    assert request["deepseek_extension"] == {"request": "trace-2"}


def test_incomplete_tool_history_is_removed_without_dropping_valid_pairs() -> None:
    message: Final[dict[str, object]] = {"type": "message", "role": "user", "content": "Continue"}
    orphaned_call: Final[dict[str, object]] = {
        "type": "function_call",
        "call_id": "call_missing_output",
        "name": "exec_command",
        "arguments": "{}",
    }
    orphaned_shell_call: Final[dict[str, object]] = {
        "type": "shell_call",
        "call_id": "call_missing_shell_output",
        "action": {"type": "exec", "command": ["pwd"]},
    }
    paired_call: Final[dict[str, object]] = {
        "type": "custom_tool_call",
        "call_id": "call_apply_patch",
        "name": "apply_patch",
        "input": "*** Begin Patch",
    }
    paired_output: Final[dict[str, object]] = {
        "type": "custom_tool_call_output",
        "call_id": "call_apply_patch",
        "output": "Done",
    }
    orphaned_output: Final[dict[str, object]] = {
        "type": "function_call_output",
        "call_id": "call_missing_call",
        "output": "Done",
    }

    request = DeepSeekResponsesAPIConfig().transform_responses_api_request(
        model="deepseek/deepseek-flash",
        input=cast(
            ResponseInputParam,
            [message, orphaned_call, orphaned_shell_call, paired_call, paired_output, orphaned_output],
        ),
        response_api_optional_request_params={},
        litellm_params=GenericLiteLLMParams(),
        headers={},
    )

    assert request["input"] == [message, paired_call, paired_output]


def test_complete_function_tool_history_is_forwarded_unchanged() -> None:
    call: Final[dict[str, object]] = {
        "type": "function_call",
        "call_id": "call_valid",
        "name": "exec_command",
        "arguments": "{}",
    }
    output: Final[dict[str, object]] = {
        "type": "function_call_output",
        "call_id": "call_valid",
        "output": "OK",
    }
    input_items: Final = cast(
        ResponseInputParam,
        [{"type": "message", "role": "user", "content": "Continue"}, call, output],
    )

    request = DeepSeekResponsesAPIConfig().transform_responses_api_request(
        model="deepseek/deepseek-flash",
        input=input_items,
        response_api_optional_request_params={},
        litellm_params=GenericLiteLLMParams(),
        headers={},
    )

    assert request["input"] == input_items


def test_assistant_message_is_moved_before_the_tool_calls_it_annotates() -> None:
    user: Final[dict[str, object]] = {"type": "message", "role": "user", "content": "Continue"}
    first_call: Final[dict[str, object]] = {
        "type": "function_call",
        "call_id": "call_first",
        "name": "exec_command",
        "arguments": "{}",
    }
    second_call: Final[dict[str, object]] = {
        "type": "function_call",
        "call_id": "call_second",
        "name": "exec_command",
        "arguments": "{}",
    }
    commentary: Final[dict[str, object]] = {
        "type": "message",
        "role": "assistant",
        "content": [{"type": "output_text", "text": "Checking both."}],
    }
    first_output: Final[dict[str, object]] = {
        "type": "function_call_output",
        "call_id": "call_first",
        "output": "one",
    }
    second_output: Final[dict[str, object]] = {
        "type": "function_call_output",
        "call_id": "call_second",
        "output": "two",
    }

    request = DeepSeekResponsesAPIConfig().transform_responses_api_request(
        model="deepseek/deepseek-flash",
        input=cast(
            ResponseInputParam,
            [user, first_call, second_call, commentary, first_output, second_output],
        ),
        response_api_optional_request_params={},
        litellm_params=GenericLiteLLMParams(),
        headers={},
    )

    assert request["input"] == [user, commentary, first_call, second_call, first_output, second_output]


def test_repeated_tool_history_keeps_only_the_first_complete_pair() -> None:
    message: Final[dict[str, object]] = {"type": "message", "role": "user", "content": "Continue"}
    call: Final[dict[str, object]] = {
        "type": "function_call",
        "call_id": "call_repeated",
        "name": "exec_command",
        "arguments": "{}",
    }
    output: Final[dict[str, object]] = {
        "type": "function_call_output",
        "call_id": "call_repeated",
        "output": "OK",
    }

    request = DeepSeekResponsesAPIConfig().transform_responses_api_request(
        model="deepseek/deepseek-flash",
        input=cast(ResponseInputParam, [message, call, call, output, output]),
        response_api_optional_request_params={},
        litellm_params=GenericLiteLLMParams(),
        headers={},
    )

    assert request["input"] == [message, call, output]


def test_tool_history_compatibility_can_be_disabled_without_disabling_native_responses() -> None:
    model_info: Final[dict[str, object]] = {
        "supported_endpoints": ["/v1/chat/completions", "/v1/responses"],
        "deepseek_tool_history_compat": False,
    }
    first_call: Final[dict[str, object]] = {
        "type": "function_call",
        "call_id": "call_first",
        "name": "exec_command",
        "arguments": "{}",
    }
    second_call: Final[dict[str, object]] = {
        "type": "function_call",
        "call_id": "call_second",
        "name": "exec_command",
        "arguments": "{}",
    }
    commentary: Final[dict[str, object]] = {
        "type": "message",
        "role": "assistant",
        "content": [{"type": "output_text", "text": "Checking both."}],
    }
    first_output: Final[dict[str, object]] = {
        "type": "function_call_output",
        "call_id": "call_first",
        "output": "one",
    }
    orphaned_call: Final[dict[str, object]] = {
        "type": "function_call",
        "call_id": "call_missing",
        "name": "exec_command",
        "arguments": "{}",
    }
    input_items: Final = cast(
        ResponseInputParam,
        [first_call, orphaned_call, second_call, commentary, first_output],
    )
    provider_config = ProviderConfigManager.get_provider_responses_api_config(
        provider="deepseek",
        model="deepseek/deepseek-flash",
        model_info=model_info,
    )

    assert isinstance(provider_config, DeepSeekResponsesAPIConfig)
    request = provider_config.transform_responses_api_request(
        model="deepseek/deepseek-flash",
        input=input_items,
        response_api_optional_request_params={},
        litellm_params=GenericLiteLLMParams(model_info=model_info),
        headers={},
    )

    assert request["input"] == input_items


@pytest.mark.parametrize(
    "event_type",
    ("response.reasoning_text.delta", "response.reasoning_text.done"),
)
def test_deepseek_reasoning_text_events_pass_through_as_generic_events(event_type: str) -> None:
    config = DeepSeekResponsesAPIConfig()
    chunk: Final[dict[str, object]] = {
        "type": event_type,
        "sequence_number": 2,
        "item_id": "rs_deepseek",
        "output_index": 0,
        "content_index": 0,
        "delta": "working",
        "text": "working",
        "deepseek_extension": {"trace": "reasoning-1"},
    }

    event = config.transform_streaming_response(
        model="deepseek-flash",
        parsed_chunk=chunk,
        logging_obj=_logging_obj(),
    )

    assert isinstance(event, GenericEvent)
    assert event.model_dump() == chunk


def test_non_stream_response_preserves_phase_and_unknown_fields() -> None:
    config = DeepSeekResponsesAPIConfig()
    body: Final[dict[str, object]] = {
        "id": "resp_deepseek",
        "object": "response",
        "created_at": 1700000000,
        "status": "completed",
        "model": "deepseek-flash",
        "deepseek_trace": {"trace": "response-1"},
        "output": [
            {
                "type": "message",
                "id": "msg_deepseek",
                "role": "assistant",
                "status": "completed",
                "phase": "final_answer",
                "content": [{"type": "output_text", "text": "OK", "annotations": []}],
                "deepseek_extension": {"item": "message-1"},
            }
        ],
        "usage": {"input_tokens": 10, "output_tokens": 2, "total_tokens": 12},
    }
    raw_response: Final = httpx.Response(
        200,
        json=body,
        request=httpx.Request("POST", "https://api.deepseek.com/responses"),
    )

    response = config.transform_response_api_response(
        model="deepseek/deepseek-flash",
        raw_response=raw_response,
        logging_obj=_logging_obj(),
    )
    dumped: Final = response.model_dump()

    assert dumped["deepseek_trace"] == {"trace": "response-1"}
    assert dumped["output"][0]["phase"] == "final_answer"
    assert dumped["output"][0]["deepseek_extension"] == {"item": "message-1"}


def test_stream_output_item_preserves_phase_and_unknown_fields() -> None:
    config = DeepSeekResponsesAPIConfig()
    chunk: Final[dict[str, object]] = {
        "type": "response.output_item.done",
        "sequence_number": 4,
        "output_index": 0,
        "item": {
            "type": "message",
            "id": "msg_deepseek",
            "role": "assistant",
            "status": "completed",
            "phase": "final_answer",
            "content": [{"type": "output_text", "text": "OK", "annotations": []}],
            "deepseek_extension": {"item": "message-1"},
        },
    }

    event = config.transform_streaming_response(
        model="deepseek-flash",
        parsed_chunk=chunk,
        logging_obj=_logging_obj(),
    )
    dumped: Final = event.model_dump()

    assert dumped["item"]["phase"] == "final_answer"
    assert dumped["item"]["deepseek_extension"] == {"item": "message-1"}


@pytest.mark.parametrize(
    "operation",
    (
        "delete_request",
        "delete_response",
        "get_request",
        "get_response",
        "list_request",
        "list_response",
        "cancel_request",
        "cancel_response",
        "compact_request",
        "compact_response",
    ),
)
def test_stateless_response_management_operations_are_rejected(operation: str) -> None:
    config = DeepSeekResponsesAPIConfig()
    logging_obj = _logging_obj()
    raw_response = httpx.Response(
        200,
        json={},
        request=httpx.Request("POST", "https://api.deepseek.com/responses"),
    )
    calls: Final[Mapping[str, Callable[[], object]]] = MappingProxyType(
        {
            "delete_request": lambda: config.transform_delete_response_api_request(
                "resp_1", "https://api.deepseek.com", GenericLiteLLMParams(), {}
            ),
            "delete_response": lambda: config.transform_delete_response_api_response(raw_response, logging_obj),
            "get_request": lambda: config.transform_get_response_api_request(
                "resp_1", "https://api.deepseek.com", GenericLiteLLMParams(), {}
            ),
            "get_response": lambda: config.transform_get_response_api_response(raw_response, logging_obj),
            "list_request": lambda: config.transform_list_input_items_request(
                "resp_1", "https://api.deepseek.com", GenericLiteLLMParams(), {}
            ),
            "list_response": lambda: config.transform_list_input_items_response(raw_response, logging_obj),
            "cancel_request": lambda: config.transform_cancel_response_api_request(
                "resp_1", "https://api.deepseek.com", GenericLiteLLMParams(), {}
            ),
            "cancel_response": lambda: config.transform_cancel_response_api_response(raw_response, logging_obj),
            "compact_request": lambda: config.transform_compact_response_api_request(
                "deepseek-flash", "hello", {}, "https://api.deepseek.com", GenericLiteLLMParams(), {}
            ),
            "compact_response": lambda: config.transform_compact_response_api_response(raw_response, logging_obj),
        }
    )

    with pytest.raises(UnsupportedParamsError):
        calls[operation]()
