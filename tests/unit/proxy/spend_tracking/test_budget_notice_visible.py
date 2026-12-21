import json
from collections.abc import AsyncGenerator
from itertools import count
from types import SimpleNamespace
from typing import Final
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import Request, Response
from fastapi.responses import JSONResponse, StreamingResponse
from openai.types.responses.response_stream_event import ResponseStreamEvent
from pydantic import TypeAdapter

import litellm
from litellm.proxy._types import UserAPIKeyAuth
from litellm.proxy.common_request_processing import ProxyBaseLLMRequestProcessing, ProxyConfig
from litellm.proxy.spend_tracking.budget_notice_injection import (
    BudgetNoticeEventTransformer,
    budget_notice_visible_text,
    create_budget_notice_event_transformer,
    inject_budget_notice_into_response,
    render_budget_notice_visible_text,
    strip_budget_notice_from_request_data,
    strip_budget_notice_from_responses_ws_frame,
    wrap_budget_notice_stream,
)
from litellm.proxy.spend_tracking.budget_notices import budget_notice_headers, has_pending_budget_notice
from litellm.proxy.utils import ProxyLogging
from litellm.types.llms.anthropic import AnthropicResponse, AnthropicResponseContentBlockToolUse
from litellm.types.llms.openai import ResponsesAPIResponse
from litellm.types.proxy.budget_notice import (
    BUDGET_NOTICE_BEGIN_MARKER,
    BUDGET_NOTICE_END_MARKER,
    BudgetNotice,
    BudgetNoticeCandidate,
    BudgetNoticeThreshold,
)
from litellm.types.utils import ModelResponse

_TOKENS: Final = count()
_JSON_OBJECT: Final = TypeAdapter(dict[str, object])
_RESPONSES_STREAM_EVENT: Final = TypeAdapter(ResponseStreamEvent)


def _token(
    *,
    threshold: float = 100.0,
    content: str = "请关注余额",
    spend: float | None = None,
    token: str | None = None,
) -> UserAPIKeyAuth:
    spend_value = threshold + 25.0 if spend is None else spend
    valid_token = UserAPIKeyAuth(token=token or f"visible-budget-notice-{next(_TOKENS)}", spend=spend_value)
    valid_token.budget_notice_candidate = BudgetNoticeCandidate(
        spend=spend_value,
        thresholds=(BudgetNoticeThreshold(amount=threshold, content=content),),
        source="key",
    )
    return valid_token


def _notice(threshold: float = 100.0, content: str = "请关注余额") -> str:
    prefix = f"当前 Key 已达到 ￥{threshold:g} 金额档位"
    message = f"{prefix}，{content}" if content else prefix
    return f"{BUDGET_NOTICE_BEGIN_MARKER}\n{message}\n{BUDGET_NOTICE_END_MARKER}\n\n"


def _sse(payload: dict[str, object], *, include_event: bool = True) -> str:
    event_type = payload.get("type")
    event_line = f"event: {event_type}\n" if include_event and isinstance(event_type, str) else ""
    return f"{event_line}data: {json.dumps(payload, ensure_ascii=False, separators=(',', ':'))}\n\n"


async def _chunks(values: list[object]) -> AsyncGenerator[object, None]:
    for value in values:
        yield value


async def _collect(stream: AsyncGenerator[object, None]) -> list[object]:
    return [chunk async for chunk in stream]


def _parse_sse_chunks(chunks: list[object]) -> list[tuple[str | None, dict[str, object]]]:
    text = "".join(chunk.decode("utf-8") if isinstance(chunk, (bytes, bytearray)) else str(chunk) for chunk in chunks)
    frames: list[tuple[str | None, dict[str, object]]] = []
    for raw_frame in text.replace("\r\n", "\n").split("\n\n"):
        if not raw_frame.strip():
            continue
        event_type: str | None = None
        data_lines: list[str] = []
        for line in raw_frame.splitlines():
            if line.startswith("event:"):
                event_type = line[len("event:") :].strip()
            elif line.startswith("data:"):
                data_lines.append(line[len("data:") :].lstrip(" "))
        if data_lines:
            frames.append((event_type, _JSON_OBJECT.validate_json("\n".join(data_lines))))
    return frames


def test_visible_text_has_fixed_prefix_markers_and_optional_custom_content() -> None:
    with_content = render_budget_notice_visible_text(
        BudgetNotice(threshold=100.0, spend=125.0, source="key", content="请关注余额")
    )
    without_content = render_budget_notice_visible_text(
        BudgetNotice(threshold=300.5, spend=325.0, source="team", content="")
    )

    assert with_content == _notice(100.0, "请关注余额")
    assert without_content == _notice(300.5, "")
    assert with_content.startswith(f"{BUDGET_NOTICE_BEGIN_MARKER}\n当前 Key 已达到 ￥100 金额档位")


def test_history_strip_only_removes_gateway_shaped_notice_blocks() -> None:
    gateway_notice = _notice()
    lookalike = f"{BUDGET_NOTICE_BEGIN_MARKER}\n这不是网关生成的提醒\n{BUDGET_NOTICE_END_MARKER}\n\n"
    code_example = f"下面是代码示例：\n```text\n{gateway_notice}```"
    request = {
        "messages": [
            {"role": "assistant", "content": gateway_notice + "模型回复"},
            {"role": "assistant", "content": lookalike + "仍需保留"},
            {"role": "assistant", "content": code_example},
        ]
    }

    cleaned = strip_budget_notice_from_request_data(request)

    assert cleaned["messages"] == [
        {"role": "assistant", "content": "模型回复"},
        {"role": "assistant", "content": lookalike + "仍需保留"},
        {"role": "assistant", "content": code_example},
    ]


def test_headers_and_response_body_reuse_one_claimed_notice() -> None:
    valid_token = _token()
    headers = budget_notice_headers(valid_token)
    visible_text = budget_notice_visible_text(valid_token)
    injected = inject_budget_notice_into_response(
        response={"choices": [{"index": 0, "message": {"role": "assistant", "content": "模型回复"}}]},
        user_api_key_dict=valid_token,
        route_type="acompletion",
    )

    assert headers["x-litellm-budget-notice"] == "100"
    assert visible_text == _notice()
    assert isinstance(injected, dict)
    message = injected["choices"][0]["message"]
    assert isinstance(message, dict)
    assert message["content"] == _notice() + "模型回复"
    assert budget_notice_headers(valid_token) == headers
    assert budget_notice_headers(_token(token=valid_token.token)) == {}


def test_non_stream_chat_model_response_keeps_type_and_hidden_params() -> None:
    valid_token = _token()
    response = ModelResponse(
        choices=[{"message": {"role": "assistant", "content": "模型回复"}}],
    )
    response.hidden_params = {"trace_id": "keep-me"}

    injected = inject_budget_notice_into_response(
        response=response,
        user_api_key_dict=valid_token,
        route_type="acompletion",
    )

    assert isinstance(injected, ModelResponse)
    assert injected is not response
    assert injected.choices[0].message.content == _notice() + "模型回复"
    assert response.choices[0].message.content == "模型回复"
    assert injected.hidden_params == {"trace_id": "keep-me"}


def test_non_stream_chat_tool_only_response_adds_visible_content_and_keeps_tools() -> None:
    valid_token = _token()
    tool_calls = [
        {
            "id": "call_1",
            "type": "function",
            "function": {"name": "search", "arguments": '{"q":"litellm"}'},
        }
    ]
    response = {
        "id": "chatcmpl-1",
        "choices": [
            {
                "index": 0,
                "finish_reason": "tool_calls",
                "message": {"role": "assistant", "content": None, "tool_calls": tool_calls},
            }
        ],
    }

    injected = inject_budget_notice_into_response(
        response=response,
        user_api_key_dict=valid_token,
        route_type="acompletion",
    )

    assert isinstance(injected, dict)
    message = injected["choices"][0]["message"]
    assert message["content"] == _notice()
    assert message["tool_calls"] == tool_calls
    assert response["choices"][0]["message"]["content"] is None


def test_non_stream_anthropic_response_inserts_notice_block_before_text_and_tools() -> None:
    valid_token = _token()
    response = {
        "id": "msg_1",
        "type": "message",
        "role": "assistant",
        "content": [
            {"type": "text", "text": "模型回复"},
            {"type": "tool_use", "id": "tool_1", "name": "search", "input": {"q": "litellm"}},
        ],
    }

    injected = inject_budget_notice_into_response(
        response=response,
        user_api_key_dict=valid_token,
        route_type="anthropic_messages",
    )

    assert isinstance(injected, dict)
    assert injected["content"] == [
        {"type": "text", "text": _notice()},
        {"type": "text", "text": "模型回复"},
        {"type": "tool_use", "id": "tool_1", "name": "search", "input": {"q": "litellm"}},
    ]
    assert len(response["content"]) == 2


def test_non_stream_anthropic_model_response_preserves_type() -> None:
    valid_token = _token()
    tool_block = AnthropicResponseContentBlockToolUse(
        type="tool_use",
        id="tool_1",
        name="search",
        input={"q": "litellm"},
    )
    response = AnthropicResponse(
        id="msg_1",
        type="message",
        role="assistant",
        content=[tool_block],
        model="claude-test",
        stop_reason="tool_use",
        stop_sequence=None,
        usage={"input_tokens": 10, "output_tokens": 5},
    )

    injected = inject_budget_notice_into_response(
        response=response,
        user_api_key_dict=valid_token,
        route_type="anthropic_messages",
    )

    assert isinstance(injected, AnthropicResponse)
    assert injected.content[0].text == _notice()
    assert injected.content[1] == tool_block
    assert len(response.content) == 1


def test_non_stream_responses_response_inserts_message_item_before_tool_output() -> None:
    valid_token = _token()
    function_call = {
        "id": "fc_1",
        "type": "function_call",
        "status": "completed",
        "call_id": "call_1",
        "name": "search",
        "arguments": '{"q":"litellm"}',
    }
    response = {"id": "resp_1", "object": "response", "status": "completed", "output": [function_call]}

    injected = inject_budget_notice_into_response(
        response=response,
        user_api_key_dict=valid_token,
        route_type="aresponses",
    )

    assert isinstance(injected, dict)
    output = injected["output"]
    assert isinstance(output, list)
    assert output[0]["type"] == "message"
    assert output[0]["role"] == "assistant"
    assert output[0]["status"] == "completed"
    assert output[0]["content"] == [{"type": "output_text", "text": _notice(), "annotations": []}]
    assert output[1] == function_call
    assert response["output"] == [function_call]


def test_non_stream_responses_model_response_preserves_type() -> None:
    valid_token = _token()
    response = ResponsesAPIResponse(
        id="resp_1",
        object="response",
        status="completed",
        created_at=1,
        output=[
            {
                "id": "fc_1",
                "type": "function_call",
                "status": "completed",
                "call_id": "call_1",
                "name": "search",
                "arguments": "{}",
            }
        ],
    )

    injected = inject_budget_notice_into_response(
        response=response,
        user_api_key_dict=valid_token,
        route_type="aresponses",
    )

    assert isinstance(injected, ResponsesAPIResponse)
    assert injected.output[0]["type"] == "message"
    assert injected.output[0]["content"][0]["text"] == _notice()
    assert injected.output[1].id == "fc_1"
    assert len(response.output) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("as_bytes", [True, False])
async def test_chat_stream_injects_notice_before_first_visible_output(as_bytes: bool) -> None:
    valid_token = _token()
    role_frame = _sse(
        {
            "id": "chatcmpl-1",
            "object": "chat.completion.chunk",
            "choices": [{"index": 0, "delta": {"role": "assistant"}, "finish_reason": None}],
        },
        include_event=False,
    )
    text_frame = _sse(
        {
            "id": "chatcmpl-1",
            "object": "chat.completion.chunk",
            "choices": [{"index": 0, "delta": {"content": "模型回复"}, "finish_reason": None}],
        },
        include_event=False,
    )
    finish_frame = _sse(
        {
            "id": "chatcmpl-1",
            "object": "chat.completion.chunk",
            "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}],
        },
        include_event=False,
    )
    full_stream = role_frame + text_frame + finish_frame
    if as_bytes:
        encoded = full_stream.encode("utf-8")
        split_at = encoded.index("模型回复".encode()) + 1
        inputs: list[object] = [encoded[:split_at], encoded[split_at:]]
    else:
        split_at = full_stream.index("模型回复") + 1
        inputs = [full_stream[:split_at], full_stream[split_at:]]

    wrapped = wrap_budget_notice_stream(_chunks(inputs), valid_token)
    outputs = await _collect(wrapped)
    events = _parse_sse_chunks(outputs)

    assert len(events) == 3
    first_delta = events[0][1]["choices"][0]["delta"]
    assert "content" not in first_delta
    second_delta = events[1][1]["choices"][0]["delta"]
    assert "content" in second_delta
    assert second_delta["content"] == _notice() + "模型回复"
    assert events[2][1]["choices"][0]["finish_reason"] == "stop"
    if valid_token.budget_notice_candidate is not None:
        assert valid_token.budget_notice is not None


@pytest.mark.asyncio
async def test_chat_stream_tool_call_delta_receives_notice() -> None:
    valid_token = _token()
    tool_calls = [
        {
            "index": 0,
            "id": "call_1",
            "type": "function",
            "function": {"name": "search", "arguments": '{"q":"litellm"}'},
        }
    ]
    frame = _sse(
        {
            "id": "chatcmpl-1",
            "object": "chat.completion.chunk",
            "choices": [{"index": 0, "delta": {"tool_calls": tool_calls}, "finish_reason": None}],
        },
        include_event=False,
    )

    outputs = await _collect(wrap_budget_notice_stream(_chunks([frame]), valid_token))
    events = _parse_sse_chunks(outputs)

    delta = events[0][1]["choices"][0]["delta"]
    assert delta["content"] == _notice()
    assert delta["tool_calls"] == tool_calls


@pytest.mark.asyncio
async def test_anthropic_stream_injects_text_block_and_shifts_existing_indexes() -> None:
    valid_token = _token()
    input_payloads: list[dict[str, object]] = [
        {"type": "ping"},
        {"type": "message_start", "message": {"id": "msg_1", "role": "assistant", "content": []}},
        {
            "type": "content_block_start",
            "index": 0,
            "content_block": {"type": "tool_use", "id": "tool_1", "name": "search", "input": {}},
        },
        {
            "type": "content_block_delta",
            "index": 0,
            "delta": {"type": "input_json_delta", "partial_json": '{"q":"litellm"}'},
        },
        {"type": "content_block_stop", "index": 0},
        {"type": "message_delta", "delta": {"stop_reason": "tool_use"}, "usage": {"output_tokens": 2}},
        {"type": "message_stop"},
    ]
    frame_text = "".join(_sse(payload) for payload in input_payloads)
    frames = [frame_text[index : index + 37] for index in range(0, len(frame_text), 37)]

    outputs = await _collect(wrap_budget_notice_stream(_chunks(list(frames)), valid_token))
    events = _parse_sse_chunks(outputs)

    assert [event_type for event_type, _ in events] == [
        "ping",
        "message_start",
        "content_block_start",
        "content_block_delta",
        "content_block_stop",
        "content_block_start",
        "content_block_delta",
        "content_block_stop",
        "message_delta",
        "message_stop",
    ]
    assert events[2][1]["index"] == 0
    assert events[2][1]["content_block"] == {"type": "text", "text": ""}
    assert events[3][1]["index"] == 0
    assert events[3][1]["delta"] == {"type": "text_delta", "text": _notice()}
    assert events[4][1]["index"] == 0
    assert events[5][1]["index"] == 1
    assert events[6][1]["index"] == 1
    assert events[7][1]["index"] == 1
    assert valid_token.budget_notice is not None


@pytest.mark.asyncio
async def test_anthropic_stream_error_before_output_does_not_claim_notice() -> None:
    valid_token = _token()
    error_frame = _sse({"type": "error", "error": {"type": "overloaded_error", "message": "busy"}})

    outputs = await _collect(wrap_budget_notice_stream(_chunks([error_frame]), valid_token))

    assert outputs == [error_frame]
    fresh_request = _token(token=valid_token.token)
    assert budget_notice_headers(fresh_request)["x-litellm-budget-notice"] == "100"


@pytest.mark.asyncio
async def test_responses_stream_injects_message_events_and_keeps_sequence_monotonic() -> None:
    valid_token = _token()
    function_call = {
        "id": "fc_1",
        "type": "function_call",
        "status": "completed",
        "call_id": "call_1",
        "name": "search",
        "arguments": '{"q":"litellm"}',
    }
    input_payloads: list[dict[str, object]] = [
        {
            "type": "response.created",
            "sequence_number": 0,
            "response": {"id": "resp_1", "status": "in_progress", "output": []},
        },
        {"type": "response.in_progress", "sequence_number": 1, "response": {"id": "resp_1"}},
        {
            "type": "response.output_item.added",
            "sequence_number": 2,
            "output_index": 0,
            "item": {**function_call, "status": "in_progress", "arguments": ""},
        },
        {
            "type": "response.function_call_arguments.delta",
            "sequence_number": 3,
            "output_index": 0,
            "item_id": "fc_1",
            "delta": '{"q":"litellm"}',
        },
        {
            "type": "response.output_item.done",
            "sequence_number": 4,
            "output_index": 0,
            "item": function_call,
        },
        {
            "type": "response.completed",
            "sequence_number": 5,
            "response": {"id": "resp_1", "status": "completed", "output": [function_call]},
        },
    ]
    frames = [_sse(payload) for payload in input_payloads]

    outputs = await _collect(wrap_budget_notice_stream(_chunks(list(frames)), valid_token))
    events = _parse_sse_chunks(outputs)

    assert [payload["type"] for _, payload in events] == [
        "response.created",
        "response.in_progress",
        "response.output_item.added",
        "response.content_part.added",
        "response.output_text.delta",
        "response.output_text.done",
        "response.content_part.done",
        "response.output_item.done",
        "response.output_item.added",
        "response.function_call_arguments.delta",
        "response.output_item.done",
        "response.completed",
    ]
    assert [payload["sequence_number"] for _, payload in events] == list(range(12))
    notice_events = events[2:8]
    assert all(payload["output_index"] == 0 for _, payload in notice_events)
    for _, payload in notice_events:
        _RESPONSES_STREAM_EVENT.validate_python(payload)
    notice_item = notice_events[0][1]["item"]
    assert isinstance(notice_item, dict)
    notice_item_id = notice_item["id"]
    assert notice_events[1][1]["item_id"] == notice_item_id
    assert notice_events[2][1]["item_id"] == notice_item_id
    assert notice_events[3][1]["item_id"] == notice_item_id
    assert notice_events[4][1]["item_id"] == notice_item_id
    assert notice_events[5][1]["item"]["id"] == notice_item_id
    assert [payload.get("output_index") for _, payload in events[8:11]] == [1, 1, 1]
    completed = events[-1][1]["response"]
    assert isinstance(completed, dict)
    assert completed["output"][0]["id"] == notice_item_id
    assert completed["output"][1] == function_call


@pytest.mark.asyncio
async def test_responses_stream_error_before_output_does_not_claim_notice() -> None:
    valid_token = _token()
    failed_frame = _sse({"type": "response.failed", "response": {"id": "resp_1", "status": "failed"}})

    outputs = await _collect(wrap_budget_notice_stream(_chunks([failed_frame]), valid_token))

    assert outputs == [failed_frame]
    fresh_request = _token(token=valid_token.token)
    assert budget_notice_headers(fresh_request)["x-litellm-budget-notice"] == "100"


@pytest.mark.asyncio
async def test_responses_incomplete_snapshot_contains_the_streamed_notice_item() -> None:
    valid_token = _token()
    model_item = {
        "id": "msg_model",
        "type": "message",
        "status": "incomplete",
        "role": "assistant",
        "content": [{"type": "output_text", "text": "部分回复", "annotations": []}],
    }
    frame = _sse(
        {
            "type": "response.incomplete",
            "sequence_number": 0,
            "response": {"id": "resp_partial", "status": "incomplete", "output": [model_item]},
        }
    )

    outputs = await _collect(wrap_budget_notice_stream(_chunks([frame]), valid_token))
    events = _parse_sse_chunks(outputs)

    assert len(events) == 7
    assert [payload["sequence_number"] for _, payload in events] == list(range(7))
    notice_item = events[0][1]["item"]
    assert isinstance(notice_item, dict)
    incomplete = events[-1][1]
    assert incomplete["type"] == "response.incomplete"
    response = incomplete["response"]
    assert isinstance(response, dict)
    assert response["output"][0]["id"] == notice_item["id"]
    assert response["output"][1] == model_item


def test_history_strip_cleans_chat_assistant_text_and_preserves_tools_and_other_roles() -> None:
    user_message = {"role": "user", "content": f"请解释 {BUDGET_NOTICE_BEGIN_MARKER}"}
    tool_message = {"role": "tool", "content": _notice() + "工具结果"}
    tool_calls = [{"id": "call_1", "type": "function", "function": {"name": "search", "arguments": "{}"}}]
    request = {
        "model": "gpt-test",
        "messages": [
            user_message,
            {"role": "assistant", "content": _notice() + "正常回复"},
            {"role": "assistant", "content": [{"type": "text", "text": _notice()}]},
            {"role": "assistant", "content": _notice(), "tool_calls": tool_calls},
            tool_message,
        ],
    }

    cleaned = strip_budget_notice_from_request_data(request)

    assert cleaned is not request
    assert cleaned["messages"] == [
        user_message,
        {"role": "assistant", "content": "正常回复"},
        {"role": "assistant", "content": None, "tool_calls": tool_calls},
        tool_message,
    ]
    assert request["messages"][1]["content"] == _notice() + "正常回复"


def test_history_strip_cleans_anthropic_content_blocks_and_drops_notice_only_message() -> None:
    tool_block = {"type": "tool_use", "id": "tool_1", "name": "search", "input": {"q": "litellm"}}
    request = {
        "messages": [
            {
                "role": "assistant",
                "content": [
                    {"type": "text", "text": _notice()},
                    {"type": "text", "text": "模型回复"},
                    tool_block,
                ],
            },
            {"role": "assistant", "content": [{"type": "text", "text": _notice()}]},
        ]
    }

    cleaned = strip_budget_notice_from_request_data(request)

    assert cleaned["messages"] == [
        {
            "role": "assistant",
            "content": [
                {"type": "text", "text": "模型回复"},
                tool_block,
            ],
        }
    ]


def test_history_strip_cleans_responses_input_messages_only() -> None:
    instructions = f"保留 {BUDGET_NOTICE_BEGIN_MARKER}"
    user_item = {"type": "message", "role": "user", "content": _notice() + "用户内容"}
    request = {
        "instructions": instructions,
        "input": [
            user_item,
            {
                "type": "message",
                "role": "assistant",
                "content": [
                    {"type": "output_text", "text": _notice()},
                    {"type": "output_text", "text": "模型回复"},
                ],
            },
            {
                "type": "message",
                "role": "assistant",
                "content": [{"type": "output_text", "text": _notice()}],
            },
        ],
    }

    cleaned = strip_budget_notice_from_request_data(request)

    assert cleaned["instructions"] == instructions
    assert cleaned["input"] == [
        user_item,
        {
            "type": "message",
            "role": "assistant",
            "content": [{"type": "output_text", "text": "模型回复"}],
        },
    ]


def _mock_proxy_logging() -> MagicMock:
    proxy_logging_obj = MagicMock(spec=ProxyLogging)
    proxy_logging_obj.during_call_hook = AsyncMock(return_value=None)
    proxy_logging_obj.update_request_status = AsyncMock(return_value=None)
    proxy_logging_obj.post_call_success_hook = AsyncMock(side_effect=lambda data, user_api_key_dict, response: response)
    proxy_logging_obj.post_call_response_headers_hook = AsyncMock(return_value={})
    return proxy_logging_obj


def _mock_logging_obj() -> MagicMock:
    logging_obj = MagicMock()
    logging_obj.litellm_call_id = "budget-notice-wiring-call"
    logging_obj.defer_async_logging = False
    logging_obj._on_deferred_stream_complete = None
    logging_obj.cost_breakdown = None
    logging_obj.finalized_cost = None
    return logging_obj


@pytest.mark.asyncio
async def test_common_request_processing_injects_visible_notice_and_matching_header(monkeypatch) -> None:
    valid_token = _token()
    logging_obj = _mock_logging_obj()
    processor = ProxyBaseLLMRequestProcessing(data={"model": "test-model", "litellm_logging_obj": logging_obj})
    proxy_logging_obj = _mock_proxy_logging()

    async def fake_route_request(**kwargs):
        async def call():
            return ModelResponse(choices=[{"message": {"role": "assistant", "content": "模型回复"}}])

        return call()

    monkeypatch.setattr(litellm.proxy.common_request_processing, "route_request", fake_route_request)
    fastapi_response = Response()

    result = await processor.base_process_llm_request(
        request=Request(scope={"type": "http", "headers": []}),
        fastapi_response=fastapi_response,
        user_api_key_dict=valid_token,
        route_type="acompletion",
        proxy_logging_obj=proxy_logging_obj,
        general_settings={},
        proxy_config=MagicMock(spec=ProxyConfig),
        select_data_generator=MagicMock(),
        is_streaming_request=False,
        skip_pre_call_logic=True,
    )

    assert isinstance(result, ModelResponse)
    assert result.choices[0].message.content == _notice() + "模型回复"
    assert fastapi_response.headers["x-litellm-budget-notice"] == "100"


@pytest.mark.asyncio
async def test_common_request_processing_wraps_stream_with_visible_notice(monkeypatch) -> None:
    valid_token = _token()
    logging_obj = _mock_logging_obj()
    processor = ProxyBaseLLMRequestProcessing(
        data={"model": "test-model", "stream": True, "litellm_logging_obj": logging_obj}
    )
    proxy_logging_obj = _mock_proxy_logging()

    def select_data_generator(**kwargs):
        async def generator():
            yield _sse(
                {
                    "id": "chatcmpl-1",
                    "object": "chat.completion.chunk",
                    "choices": [{"index": 0, "delta": {"role": "assistant"}, "finish_reason": None}],
                },
                include_event=False,
            )
            yield _sse(
                {
                    "id": "chatcmpl-1",
                    "object": "chat.completion.chunk",
                    "choices": [{"index": 0, "delta": {"content": "模型回复"}, "finish_reason": None}],
                },
                include_event=False,
            )
            yield _sse(
                {
                    "id": "chatcmpl-1",
                    "object": "chat.completion.chunk",
                    "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}],
                },
                include_event=False,
            )

        return generator()

    async def fake_route_request(**kwargs):
        async def call():
            return SimpleNamespace(_hidden_params={}, fallback_headers_adopted=False)

        return call()

    monkeypatch.setattr(litellm.proxy.common_request_processing, "route_request", fake_route_request)

    result = await processor.base_process_llm_request(
        request=Request(scope={"type": "http", "headers": []}),
        fastapi_response=Response(),
        user_api_key_dict=valid_token,
        route_type="acompletion",
        proxy_logging_obj=proxy_logging_obj,
        general_settings={},
        proxy_config=MagicMock(spec=ProxyConfig),
        select_data_generator=select_data_generator,
        is_streaming_request=True,
        skip_pre_call_logic=True,
    )

    assert isinstance(result, StreamingResponse)
    assert result.headers["x-litellm-budget-notice"] == "100"
    body_chunks = [chunk async for chunk in result.body_iterator]
    events = _parse_sse_chunks(body_chunks)
    assert events[1][1]["choices"][0]["delta"]["content"] == _notice() + "模型回复"


@pytest.mark.asyncio
async def test_common_streaming_error_before_output_keeps_notice_pending(monkeypatch) -> None:
    valid_token = _token()
    logging_obj = _mock_logging_obj()
    processor = ProxyBaseLLMRequestProcessing(
        data={"model": "test-model", "stream": True, "litellm_logging_obj": logging_obj}
    )
    proxy_logging_obj = _mock_proxy_logging()
    error_frame = _sse(
        {"error": {"message": "busy", "type": "server_error", "code": "500"}},
        include_event=False,
    )

    def select_data_generator(**kwargs):
        return _chunks([error_frame])

    async def fake_route_request(**kwargs):
        async def call():
            return SimpleNamespace(_hidden_params={}, fallback_headers_adopted=False)

        return call()

    monkeypatch.setattr(litellm.proxy.common_request_processing, "route_request", fake_route_request)

    result = await processor.base_process_llm_request(
        request=Request(scope={"type": "http", "headers": []}),
        fastapi_response=Response(),
        user_api_key_dict=valid_token,
        route_type="acompletion",
        proxy_logging_obj=proxy_logging_obj,
        general_settings={},
        proxy_config=MagicMock(spec=ProxyConfig),
        select_data_generator=select_data_generator,
        is_streaming_request=True,
        skip_pre_call_logic=True,
    )

    assert isinstance(result, JSONResponse)
    assert "x-litellm-budget-notice" not in result.headers
    assert valid_token.budget_notice_resolved is False
    assert has_pending_budget_notice(valid_token)


@pytest.mark.asyncio
async def test_common_text_completion_stream_does_not_receive_chat_notice(monkeypatch) -> None:
    valid_token = _token()
    logging_obj = _mock_logging_obj()
    processor = ProxyBaseLLMRequestProcessing(
        data={"model": "test-model", "stream": True, "litellm_logging_obj": logging_obj}
    )
    proxy_logging_obj = _mock_proxy_logging()
    frame = _sse(
        {
            "id": "cmpl-1",
            "object": "text_completion",
            "choices": [{"index": 0, "text": "模型回复", "finish_reason": "stop"}],
        },
        include_event=False,
    )

    def select_data_generator(**kwargs):
        return _chunks([frame])

    async def fake_route_request(**kwargs):
        async def call():
            return SimpleNamespace(_hidden_params={}, fallback_headers_adopted=False)

        return call()

    monkeypatch.setattr(litellm.proxy.common_request_processing, "route_request", fake_route_request)

    result = await processor.base_process_llm_request(
        request=Request(scope={"type": "http", "headers": []}),
        fastapi_response=Response(),
        user_api_key_dict=valid_token,
        route_type="atext_completion",
        proxy_logging_obj=proxy_logging_obj,
        general_settings={},
        proxy_config=MagicMock(spec=ProxyConfig),
        select_data_generator=select_data_generator,
        is_streaming_request=True,
        skip_pre_call_logic=True,
    )

    assert isinstance(result, StreamingResponse)
    assert result.headers["x-litellm-budget-notice"] == "100"
    body_chunks = [chunk async for chunk in result.body_iterator]
    body = "".join(
        chunk.decode("utf-8") if isinstance(chunk, (bytes, bytearray)) else str(chunk) for chunk in body_chunks
    )
    assert BUDGET_NOTICE_BEGIN_MARKER not in body
    assert '"delta"' not in body


@pytest.mark.asyncio
async def test_common_processing_strips_history_before_hooks_and_route(monkeypatch) -> None:
    processor = ProxyBaseLLMRequestProcessing(
        data={
            "model": "test-model",
            "messages": [{"role": "assistant", "content": _notice() + "模型回复"}],
        }
    )
    request = MagicMock(spec=Request)
    request.headers = {}
    captured: dict[str, object] = {}

    async def fake_add_litellm_data_to_request(**kwargs):
        captured["add"] = kwargs["data"]["messages"]
        return kwargs["data"]

    async def fake_pre_call_hook(user_api_key_dict, data, call_type, skip_guardrails=False):
        captured["hook"] = data["messages"]
        return data

    proxy_logging_obj = MagicMock(spec=ProxyLogging)
    proxy_logging_obj.pre_call_hook = AsyncMock(side_effect=fake_pre_call_hook)
    monkeypatch.setattr(
        litellm.proxy.common_request_processing,
        "add_litellm_data_to_request",
        fake_add_litellm_data_to_request,
    )

    returned_data, _ = await processor.common_processing_pre_call_logic(
        request=request,
        general_settings={},
        user_api_key_dict=_token(),
        proxy_logging_obj=proxy_logging_obj,
        proxy_config=MagicMock(spec=ProxyConfig),
        route_type="acompletion",
    )

    expected = [{"role": "assistant", "content": "模型回复"}]
    assert captured["add"] == expected
    assert captured["hook"] == expected
    assert returned_data["messages"] == expected


@pytest.mark.parametrize("nested", [True, False])
def test_responses_ws_frame_sanitizer_cleans_only_assistant_history(nested: bool) -> None:
    user_message = {"type": "message", "role": "user", "content": "用户内容"}
    assistant_message = {
        "type": "message",
        "role": "assistant",
        "content": [
            {"type": "output_text", "text": _notice()},
            {"type": "output_text", "text": "模型回复"},
        ],
    }
    params = {"model": "test-model", "input": [user_message, assistant_message]}
    frame = {"type": "response.create", **({"response": params} if nested else params)}

    cleaned = json.loads(strip_budget_notice_from_responses_ws_frame(json.dumps(frame)))

    cleaned_params = cleaned["response"] if nested else cleaned
    assert cleaned_params["input"] == [
        user_message,
        {
            "type": "message",
            "role": "assistant",
            "content": [{"type": "output_text", "text": "模型回复"}],
        },
    ]


def test_responses_ws_event_transformer_waits_for_visible_output_before_claim() -> None:
    valid_token = _token()
    transformer = BudgetNoticeEventTransformer(valid_token)

    transformer.transform_json_event(
        json.dumps(
            {
                "type": "response.created",
                "sequence_number": 0,
                "response": {"id": "resp_1", "status": "in_progress", "output": []},
            }
        )
    )
    transformer.transform_json_event(
        json.dumps(
            {
                "type": "response.failed",
                "sequence_number": 1,
                "response": {"id": "resp_1", "status": "failed", "output": []},
            }
        )
    )

    assert valid_token.budget_notice_resolved is False
    assert has_pending_budget_notice(valid_token)

    retry = BudgetNoticeEventTransformer(valid_token)
    retry.transform_json_event(
        json.dumps(
            {
                "type": "response.created",
                "sequence_number": 0,
                "response": {"id": "resp_2", "status": "in_progress", "output": []},
            }
        )
    )
    outbound = retry.transform_json_event(
        json.dumps(
            {
                "type": "response.output_item.added",
                "sequence_number": 1,
                "output_index": 0,
                "item": {
                    "id": "msg_1",
                    "type": "message",
                    "status": "in_progress",
                    "role": "assistant",
                    "content": [],
                },
            }
        )
    )

    assert any(BUDGET_NOTICE_BEGIN_MARKER in event for event in outbound)
    assert valid_token.budget_notice_resolved is True


@pytest.mark.asyncio
async def test_responses_ws_notice_factory_uses_fresh_turn_state_and_rechecks_spend() -> None:
    valid_token = _token()
    candidate = valid_token.budget_notice_candidate
    assert candidate is not None
    prepare = AsyncMock(return_value=candidate)

    with patch(
        "litellm.proxy.spend_tracking.budget_notice_injection.prepare_budget_notice_candidate",
        new=prepare,
    ):
        transformer = await create_budget_notice_event_transformer(valid_token)

    assert transformer is not None
    prepare.assert_awaited_once_with(valid_token=valid_token, spend=None)
    outbound = transformer.transform_json_event(
        json.dumps(
            {
                "type": "response.output_item.added",
                "sequence_number": 0,
                "output_index": 0,
                "item": {
                    "id": "msg_1",
                    "type": "message",
                    "status": "in_progress",
                    "role": "assistant",
                    "content": [],
                },
            }
        )
    )

    assert any(BUDGET_NOTICE_BEGIN_MARKER in event for event in outbound)
    assert valid_token.budget_notice_resolved is False
    assert valid_token.budget_notice is None


@pytest.mark.asyncio
async def test_native_responses_ws_warmup_does_not_prepare_notice() -> None:
    from litellm.responses.streaming_iterator import ResponsesWebSocketStreaming

    factory = AsyncMock(return_value=MagicMock())
    streaming = ResponsesWebSocketStreaming(
        websocket=MagicMock(),
        backend_ws=MagicMock(),
        logging_obj=MagicMock(),
        budget_notice_factory=factory,
    )

    await streaming._prepare_budget_notice_transformer(  # pyright: ignore[reportPrivateUsage]  # native warmup gate
        json.dumps({"type": "response.create", "response": {"generate": False, "input": []}})
    )

    factory.assert_not_awaited()
    assert streaming._budget_notice_transformer is None  # pyright: ignore[reportPrivateUsage]  # native warmup gate
