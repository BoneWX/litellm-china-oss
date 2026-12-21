import json
import re
import uuid
from collections.abc import AsyncGenerator, AsyncIterator, Mapping, Sequence, Sized
from dataclasses import dataclass
from itertools import chain
from typing import (
    Final,
    Literal,
    TypeAlias,
    cast,  # noqa: TID251  # Responses output includes legacy untyped dicts
    overload,
)

from pydantic import BaseModel, TypeAdapter, ValidationError

from litellm.proxy.spend_tracking.budget_notices import (
    has_pending_budget_notice,
    prepare_budget_notice_candidate,
    resolve_budget_notice,
)
from litellm.types.llms.anthropic import AnthropicResponse, AnthropicResponseContentBlockText
from litellm.types.llms.openai import ResponsesAPIResponse
from litellm.types.proxy.auth.user_api_key_auth import UserAPIKeyAuth
from litellm.types.proxy.budget_notice import (
    BUDGET_NOTICE_BEGIN_MARKER,
    BUDGET_NOTICE_END_MARKER,
    BudgetNotice,
    format_budget_notice_amount,
)
from litellm.types.utils import Choices, Message, ModelResponse

_JsonObject: TypeAlias = dict[str, object]
_ProtocolKind: TypeAlias = Literal["chat", "anthropic", "responses"]

_JSON_OBJECT_ADAPTER: Final = TypeAdapter(dict[str, object])

_ANTHROPIC_STREAM_EVENTS: Final = frozenset(
    {
        "message_start",
        "content_block_start",
        "content_block_delta",
        "content_block_stop",
        "message_delta",
        "message_stop",
        "ping",
    }
)
_ANTHROPIC_OUTPUT_EVENTS: Final = frozenset(
    {
        "content_block_start",
        "content_block_delta",
        "content_block_stop",
        "message_delta",
        "message_stop",
    }
)
_ANTHROPIC_BLOCK_EVENTS: Final = frozenset({"content_block_start", "content_block_delta", "content_block_stop"})
_TEXT_CONTENT_PART_TYPES: Final = frozenset({"text", "output_text", "input_text"})
_RESPONSES_OUTPUT_PREFIXES: Final = (
    "response.output_",
    "response.content_part_",
    "response.reasoning_",
    "response.refusal_",
    "response.function_call_arguments_",
    "response.code_interpreter_call_",
    "response.file_search_call_",
    "response.web_search_call_",
    "response.mcp_",
    "response.image_generation_call_",
    "response.compaction_",
)
_PRESERVED_EMPTY_ASSISTANT_FIELDS: Final = (
    "tool_calls",
    "function_call",
    "refusal",
    "audio",
    "images",
    "reasoning_content",
    "thinking_blocks",
    "reasoning_items",
    "annotations",
)
_RESPONSES_NOTICE_ID_PREFIX: Final = "msg_litellm_budget_notice_"
_SSE_BOUNDARY: Final = re.compile(r"\r\n\r\n|\n\n|\r\r")
_SSE_BYTE_BOUNDARY: Final = re.compile(rb"\r\n\r\n|\n\n|\r\r")
_NOTICE_BLOCK: Final = re.compile(
    r"\A"
    + re.escape(BUDGET_NOTICE_BEGIN_MARKER)
    + r"(?:\r\n|\r|\n)当前 Key 已达到 ￥[^\r\n]+(?:\r\n|\r|\n)"
    + re.escape(BUDGET_NOTICE_END_MARKER)
    + r"(?:(?:\r\n|\r|\n){0,2})",
    re.DOTALL,
)


@dataclass(frozen=True, slots=True)
class _StreamPayload:
    payload: _JsonObject
    include_event: bool
    changed: bool


@dataclass(slots=True)
class _StreamState:
    valid_token: UserAPIKeyAuth
    claim_before_visible_output: bool = True
    protocol: _ProtocolKind | None = None
    notice_text: str | None = None
    notice_loaded: bool = False
    suppressed: bool = False
    injected: bool = False
    responses_item_id: str | None = None
    responses_sequence_shift: int = 0

    def _get_notice_text(self) -> str | None:
        if not self.notice_loaded:
            self.notice_text = budget_notice_visible_text(self.valid_token)
            self.notice_loaded = True
        return self.notice_text

    def transform(self, payload: _JsonObject, include_event: bool) -> Sequence[_StreamPayload]:
        if self.suppressed:
            return (_StreamPayload(payload=payload, include_event=include_event, changed=False),)
        protocol: Final = self.protocol or _detect_stream_protocol(payload)
        if protocol is None:
            if _is_error_payload(payload):
                self.suppressed = True
            return (_StreamPayload(payload=payload, include_event=include_event, changed=False),)
        self.protocol = protocol
        if (
            self.claim_before_visible_output
            and not self.notice_loaded
            and not _stream_event_is_failure(payload=payload, protocol=protocol)
        ):
            self._get_notice_text()
        if protocol == "chat":
            return self._transform_chat(payload, include_event)
        if protocol == "anthropic":
            return self._transform_anthropic(payload, include_event)
        return self._transform_responses(payload, include_event)

    def _transform_chat(self, payload: _JsonObject, include_event: bool) -> Sequence[_StreamPayload]:
        if self.injected:
            return (_StreamPayload(payload=payload, include_event=include_event, changed=False),)
        if _is_error_payload(payload):
            self.suppressed = True
            return (_StreamPayload(payload=payload, include_event=include_event, changed=False),)
        choices: Final = _as_list(payload.get("choices"))
        if not choices:
            return (_StreamPayload(payload=payload, include_event=include_event, changed=False),)
        if _value_contains_notice(choices):
            self.injected = True
            return (_StreamPayload(payload=payload, include_event=include_event, changed=False),)
        notice_text: Final = self._get_notice_text()
        if notice_text is None:
            self.suppressed = True
            return (_StreamPayload(payload=payload, include_event=include_event, changed=False),)
        injected: Final = _inject_chat_chunk_notice(payload=payload, choices=choices, notice_text=notice_text)
        if injected is None:
            return (_StreamPayload(payload=payload, include_event=include_event, changed=False),)
        self.injected = True
        return (_StreamPayload(payload=injected, include_event=include_event, changed=True),)

    def _transform_anthropic(self, payload: _JsonObject, include_event: bool) -> Sequence[_StreamPayload]:
        event_type: Final = _as_str(payload.get("type"))
        if _is_error_payload(payload):
            if not self.injected:
                self.suppressed = True
            return (_StreamPayload(payload=payload, include_event=include_event, changed=False),)
        if event_type == "message_start":
            return (_StreamPayload(payload=payload, include_event=include_event, changed=False),)
        if not self.injected and event_type in _ANTHROPIC_OUTPUT_EVENTS:
            notice_text: Final = self._get_notice_text()
            if notice_text is None:
                self.suppressed = True
                return (_StreamPayload(payload=payload, include_event=include_event, changed=False),)
            self.injected = True
            notice_payloads: Final = tuple(
                _StreamPayload(payload=item, include_event=include_event, changed=True)
                for item in _anthropic_notice_events(notice_text)
            )
            if event_type in _ANTHROPIC_BLOCK_EVENTS:
                index: Final = _as_int(payload.get("index"))
                shifted: Final = payload if index is None else {**payload, "index": index + 1}
                return (*notice_payloads, _StreamPayload(payload=shifted, include_event=include_event, changed=True))
            return (*notice_payloads, _StreamPayload(payload=payload, include_event=include_event, changed=False))
        if event_type not in _ANTHROPIC_BLOCK_EVENTS or not self.injected:
            return (_StreamPayload(payload=payload, include_event=include_event, changed=False),)
        block_index: Final = _as_int(payload.get("index"))
        shifted_block: Final = payload if block_index is None else {**payload, "index": block_index + 1}
        return (_StreamPayload(payload=shifted_block, include_event=include_event, changed=True),)

    def _transform_responses(self, payload: _JsonObject, include_event: bool) -> Sequence[_StreamPayload]:
        event_type: Final = _as_str(payload.get("type"))
        if event_type is None:
            return (_StreamPayload(payload=payload, include_event=include_event, changed=False),)
        if event_type in {"response.failed", "error"} and not self.injected:
            self.suppressed = True
            return (_StreamPayload(payload=payload, include_event=include_event, changed=False),)
        should_inject: Final = not self.injected and _responses_event_starts_output(
            payload=payload,
            event_type=event_type,
        )
        notice_payloads: Final = self._responses_notice_payloads(payload, include_event) if should_inject else ()
        if self.injected:
            shifted: Final = self._shift_responses_payload(payload=payload, event_type=event_type)
            return (*notice_payloads, _StreamPayload(payload=shifted, include_event=include_event, changed=True))
        return (_StreamPayload(payload=payload, include_event=include_event, changed=False),)

    def _responses_notice_payloads(
        self,
        payload: _JsonObject,
        include_event: bool,
    ) -> Sequence[_StreamPayload]:
        notice_text: Final = self._get_notice_text()
        if notice_text is None:
            self.suppressed = True
            return ()
        base_sequence: Final = _as_int(payload.get("sequence_number"))
        self.responses_item_id = f"{_RESPONSES_NOTICE_ID_PREFIX}{uuid.uuid4().hex}"
        self.responses_sequence_shift = 6 if base_sequence is not None else 0
        self.injected = True
        return tuple(
            _StreamPayload(payload=item, include_event=include_event, changed=True)
            for item in _responses_notice_events(
                item_id=self.responses_item_id,
                notice_text=notice_text,
                base_sequence_number=base_sequence,
            )
        )

    def _shift_responses_payload(self, payload: _JsonObject, event_type: str) -> _JsonObject:
        shifted: Final = dict(payload)
        output_index: Final = _as_int(shifted.get("output_index"))
        if output_index is not None:
            shifted["output_index"] = output_index + 1
        sequence_number: Final = _as_int(shifted.get("sequence_number"))
        if self.responses_sequence_shift and sequence_number is not None:
            shifted["sequence_number"] = sequence_number + self.responses_sequence_shift
        if (
            event_type in {"response.completed", "response.incomplete"}
            and self.responses_item_id is not None
            and self.notice_text is not None
        ):
            response: Final = _as_dict(shifted.get("response"))
            if response is not None:
                existing_items: Final = _as_list(response.get("output")) or ()
                completed_items: Final = (
                    existing_items
                    if _contains_item_id(existing_items, self.responses_item_id)
                    else (
                        _responses_completed_notice_item(
                            item_id=self.responses_item_id,
                            notice_text=self.notice_text,
                        ),
                        *existing_items,
                    )
                )
                shifted["response"] = {**response, "output": list(completed_items)}
        return shifted


def render_budget_notice_visible_text(notice: BudgetNotice) -> str:
    prefix: Final = f"当前 Key 已达到 ￥{format_budget_notice_amount(notice.threshold)} 金额档位"
    message: Final = f"{prefix}，{notice.content}" if notice.content else prefix
    return f"{BUDGET_NOTICE_BEGIN_MARKER}\n{message}\n{BUDGET_NOTICE_END_MARKER}\n\n"


def budget_notice_visible_text(valid_token: UserAPIKeyAuth) -> str | None:
    notice: Final = resolve_budget_notice(valid_token)
    if notice is None:
        return None
    return render_budget_notice_visible_text(notice)


class BudgetNoticeEventTransformer:
    __slots__ = ("_state",)

    def __init__(self, valid_token: UserAPIKeyAuth) -> None:
        self._state = _StreamState(valid_token=valid_token, claim_before_visible_output=False)

    def transform_json_event(self, raw_event: str) -> tuple[str, ...]:
        try:
            payload: Final = _JSON_OBJECT_ADAPTER.validate_json(raw_event)
        except ValidationError:
            return (raw_event,)
        outputs: Final = self._state.transform(payload=payload, include_event=False)
        if len(outputs) == 1 and not outputs[0].changed:
            return (raw_event,)
        return tuple(
            json.dumps(
                output.payload,
                ensure_ascii=False,
                separators=(",", ":"),
            )
            for output in outputs
        )


async def create_budget_notice_event_transformer(
    valid_token: UserAPIKeyAuth | None,
) -> BudgetNoticeEventTransformer | None:
    if valid_token is None:
        return None
    candidate: Final = await prepare_budget_notice_candidate(valid_token=valid_token, spend=None)
    turn_token: Final = valid_token.model_copy(
        update={
            "budget_notice_candidate": candidate,
            "budget_notice": None,
            "budget_notice_resolved": False,
        }
    )
    if not has_pending_budget_notice(turn_token):
        return None
    return BudgetNoticeEventTransformer(turn_token)


def strip_budget_notice_from_responses_ws_frame(raw_frame: str) -> str:
    try:
        payload: Final = _JSON_OBJECT_ADAPTER.validate_json(raw_frame)
    except ValidationError:
        return raw_frame
    if payload.get("type") != "response.create":
        return raw_frame
    nested: Final = _as_dict(payload.get("response"))
    target: Final = nested if nested is not None else payload
    cleaned: Final = strip_budget_notice_from_request_data(target)
    if cleaned is target:
        return raw_frame
    updated: Final = {**payload, "response": cleaned} if nested is not None else cleaned
    return json.dumps(updated, ensure_ascii=False, separators=(",", ":"))


def may_have_budget_notice(valid_token: UserAPIKeyAuth) -> bool:
    return valid_token.budget_notice_candidate is not None or valid_token.budget_notice is not None


def has_resolved_budget_notice(valid_token: UserAPIKeyAuth) -> bool:
    return isinstance(valid_token.budget_notice, BudgetNotice)


def strip_budget_notice_markup(text: str) -> str:
    if BUDGET_NOTICE_BEGIN_MARKER not in text:
        return text
    cleaned: Final = _NOTICE_BLOCK.sub("", text, count=1)
    return "" if cleaned != text and not cleaned.strip() else cleaned


def strip_budget_notice_from_request_data(request_data: _JsonObject) -> _JsonObject:
    cleaned_messages, messages_changed = _strip_message_collection(request_data.get("messages"))
    cleaned_input, input_changed = _strip_message_collection(request_data.get("input"))
    if not messages_changed and not input_changed:
        return request_data
    return {
        **request_data,
        **({"messages": cleaned_messages} if messages_changed else {}),
        **({"input": cleaned_input} if input_changed else {}),
    }


def inject_budget_notice_into_response(
    response: object,
    user_api_key_dict: UserAPIKeyAuth,
    route_type: str | None = None,
) -> object:
    if response is None:
        return response
    if isinstance(response, ModelResponse):
        chat_notice: Final = budget_notice_visible_text(user_api_key_dict)
        return response if chat_notice is None else _inject_chat_model_response(response, chat_notice)
    if isinstance(response, ResponsesAPIResponse):
        responses_notice: Final = budget_notice_visible_text(user_api_key_dict)
        return response if responses_notice is None else _inject_responses_model_response(response, responses_notice)
    if isinstance(response, AnthropicResponse):
        anthropic_notice: Final = budget_notice_visible_text(user_api_key_dict)
        return response if anthropic_notice is None else _inject_anthropic_model_response(response, anthropic_notice)
    response_dict: Final = _as_dict(response)
    if response_dict is None:
        return response
    protocol: Final = _response_mapping_protocol(response=response_dict, route_type=route_type)
    if protocol is None:
        return response
    mapping_notice: Final = budget_notice_visible_text(user_api_key_dict)
    if mapping_notice is None:
        return response
    if protocol == "anthropic":
        return _inject_anthropic_mapping_response(response_dict, mapping_notice)
    if protocol == "responses":
        return _inject_responses_mapping_response(response_dict, mapping_notice)
    return _inject_chat_mapping_response(response_dict, mapping_notice)


@dataclass(slots=True)
class _StreamBuffer:
    byte_buffer: bytes = b""
    text_buffer: str = ""
    kind: Literal["bytes", "text"] | None = None

    def consume(self, chunk: object, state: _StreamState) -> tuple[Sequence[object], bool]:
        if isinstance(chunk, (bytes, bytearray)):
            raw: Final = bytes(chunk)
            if not raw:
                return (), True
            flushed: Final = self._flush_other_kind("bytes", state)
            self.kind = "bytes"
            frames, self.byte_buffer = _extract_byte_sse_frames(buffer=self.byte_buffer + raw)
            return (*flushed, *_transform_byte_frames(frames=frames, state=state)), True
        if isinstance(chunk, str):
            if not chunk:
                return (), True
            flushed_text: Final = self._flush_other_kind("text", state)
            self.kind = "text"
            frames_text, self.text_buffer = _extract_sse_frames(buffer=self.text_buffer + chunk)
            return (*flushed_text, *_transform_text_frames(frames=frames_text, state=state)), True
        return self.flush(state), False

    def flush(self, state: _StreamState) -> Sequence[object]:
        if self.kind == "bytes" and self.byte_buffer:
            pending_bytes: Final = self.byte_buffer
            self.byte_buffer = b""
            return _transform_byte_frames(frames=(pending_bytes,), state=state)
        if self.kind == "text" and self.text_buffer:
            pending_text: Final = self.text_buffer
            self.text_buffer = ""
            return _transform_text_frames(frames=(pending_text,), state=state)
        return ()

    def _flush_other_kind(
        self,
        next_kind: Literal["bytes", "text"],
        state: _StreamState,
    ) -> Sequence[object]:
        if self.kind is None or self.kind == next_kind:
            return ()
        return self.flush(state)


@overload
def wrap_budget_notice_stream(
    stream: AsyncIterator[str],
    user_api_key_dict: UserAPIKeyAuth,
) -> AsyncGenerator[str, None]: ...


@overload
def wrap_budget_notice_stream(
    stream: AsyncIterator[bytes],
    user_api_key_dict: UserAPIKeyAuth,
) -> AsyncGenerator[bytes, None]: ...


async def wrap_budget_notice_stream(
    stream: AsyncIterator[object],
    user_api_key_dict: UserAPIKeyAuth,
) -> AsyncGenerator[object, None]:
    if not may_have_budget_notice(user_api_key_dict):
        async for chunk in stream:
            yield chunk
        return
    state: Final = _StreamState(valid_token=user_api_key_dict)
    buffer: Final = _StreamBuffer()
    async for chunk in stream:
        outputs, consumed = buffer.consume(chunk, state)
        for output in outputs:
            yield output
        if consumed:
            continue
        payload = _as_dict(chunk)
        if payload is None:
            yield chunk
            continue
        transformed = state.transform(payload=dict(payload), include_event=False)
        for output in transformed:
            yield output.payload if output.changed else payload
    for output in buffer.flush(state):
        yield output


def _transform_byte_frames(frames: Sequence[bytes], state: _StreamState) -> Sequence[bytes]:
    return tuple(
        chain.from_iterable(_transform_byte_frame(frame_bytes=frame_bytes, state=state) for frame_bytes in frames)
    )


def _transform_byte_frame(frame_bytes: bytes, state: _StreamState) -> Sequence[bytes]:
    try:
        frame: Final = frame_bytes.decode("utf-8")
    except UnicodeDecodeError:
        return (frame_bytes,)
    return tuple(output.encode("utf-8") for output in _transform_sse_frame(frame=frame, state=state))


def _transform_text_frames(frames: Sequence[str], state: _StreamState) -> Sequence[str]:
    return tuple(chain.from_iterable(_transform_sse_frame(frame=frame, state=state) for frame in frames))


def _transform_sse_frame(frame: str, state: _StreamState) -> Sequence[str]:
    payload: Final = _parse_sse_payload(frame)
    if payload is None:
        return (frame,)
    include_event: Final = _frame_has_event_line(frame)
    outputs: Final = state.transform(payload=payload, include_event=include_event)
    if len(outputs) == 1 and not outputs[0].changed:
        return (frame,)
    newline: Final = "\r\n" if "\r\n" in frame else "\r" if "\r" in frame else "\n"
    return tuple(
        _render_sse_frame(
            payload=output.payload,
            include_event=output.include_event,
            newline=newline,
        )
        for output in outputs
    )


def _extract_sse_frames(buffer: str) -> tuple[Sequence[str], str]:
    ends: Final = tuple(match.end() for match in _SSE_BOUNDARY.finditer(buffer))
    if not ends:
        return (), buffer
    starts: Final = (0, *ends[:-1])
    return tuple(buffer[start:end] for start, end in zip(starts, ends)), buffer[ends[-1] :]


def _extract_byte_sse_frames(buffer: bytes) -> tuple[Sequence[bytes], bytes]:
    ends: Final = tuple(match.end() for match in _SSE_BYTE_BOUNDARY.finditer(buffer))
    if not ends:
        return (), buffer
    starts: Final = (0, *ends[:-1])
    return tuple(buffer[start:end] for start, end in zip(starts, ends)), buffer[ends[-1] :]


def _parse_sse_payload(frame: str) -> _JsonObject | None:
    data_lines: Final = tuple(line[5:].lstrip(" ") for line in frame.splitlines() if line.lstrip().startswith("data:"))
    if not data_lines:
        return None
    raw_data: Final = "\n".join(data_lines).strip()
    if raw_data == "[DONE]":
        return None
    try:
        return _JSON_OBJECT_ADAPTER.validate_json(raw_data)
    except ValidationError:
        return None


def _frame_has_event_line(frame: str) -> bool:
    return any(line.lstrip().startswith("event:") for line in frame.splitlines())


def _render_sse_frame(payload: _JsonObject, include_event: bool, newline: str) -> str:
    event_type: Final = _as_str(payload.get("type"))
    event_line: Final = f"event: {event_type}{newline}" if include_event and event_type is not None else ""
    data: Final = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    return f"{event_line}data: {data}{newline}{newline}"


def _detect_stream_protocol(payload: _JsonObject) -> _ProtocolKind | None:
    event_type: Final = _as_str(payload.get("type"))
    if payload.get("object") == "chat.completion.chunk":
        return "chat"
    choices: Final = _as_list(payload.get("choices"))
    if choices is not None and any(_is_chat_stream_choice(choice) for choice in choices):
        return "chat"
    if event_type is not None and event_type.startswith("response."):
        return "responses"
    if event_type is not None and event_type in _ANTHROPIC_STREAM_EVENTS:
        return "anthropic"
    return None


def _is_chat_stream_choice(choice: object) -> bool:
    choice_dict: Final = _as_dict(choice)
    return choice_dict is not None and "delta" in choice_dict


def _is_error_payload(payload: _JsonObject) -> bool:
    event_type: Final = _as_str(payload.get("type"))
    return event_type == "error" or ("error" in payload and "choices" not in payload and "output" not in payload)


def _stream_event_is_failure(payload: _JsonObject, protocol: _ProtocolKind) -> bool:
    event_type: Final = _as_str(payload.get("type"))
    if _is_error_payload(payload):
        return True
    return protocol == "responses" and event_type == "response.failed"


def _responses_event_starts_output(payload: _JsonObject, event_type: str) -> bool:
    if _as_int(payload.get("output_index")) is not None:
        return True
    if event_type in {"response.completed", "response.incomplete"}:
        return True
    return event_type.startswith(_RESPONSES_OUTPUT_PREFIXES)


def _inject_chat_chunk_notice(
    payload: _JsonObject,
    choices: Sequence[object],
    notice_text: str,
) -> _JsonObject | None:
    for index, raw_choice in enumerate(choices):
        choice = _as_dict(raw_choice)
        if choice is None or not _chat_choice_is_visible(choice):
            continue
        delta = _as_dict(choice.get("delta")) or {}
        updated_delta = {**delta, "content": _prepend_chat_text(delta.get("content"), notice_text)}
        updated_choice = {**choice, "delta": updated_delta}
        updated_choices = [*choices]
        updated_choices[index] = updated_choice
        return {**payload, "choices": updated_choices}
    return None


def _chat_choice_is_visible(choice: Mapping[str, object]) -> bool:
    delta: Final = _as_dict(choice.get("delta"))
    if delta is not None:
        content: Final = delta.get("content")
        if isinstance(content, str) and content:
            return True
        content_items: Final = _as_list(content)
        if content_items:
            return True
        if any(_has_nonempty_value(delta.get(field)) for field in ("tool_calls", "function_call", "refusal")):
            return True
    return choice.get("finish_reason") is not None


def _prepend_chat_text(content: object, notice_text: str) -> object:
    if content is None:
        return notice_text
    if isinstance(content, str):
        return notice_text + content
    content_items: Final = _as_list(content)
    if content_items is not None:
        return [{"type": "text", "text": notice_text}, *content_items]
    return notice_text


def _prepend_chat_message_content(content: str | None, notice_text: str) -> str:
    return notice_text + (content or "")


def _anthropic_notice_events(notice_text: str) -> tuple[_JsonObject, ...]:
    return (
        {
            "type": "content_block_start",
            "index": 0,
            "content_block": {"type": "text", "text": ""},
        },
        {
            "type": "content_block_delta",
            "index": 0,
            "delta": {"type": "text_delta", "text": notice_text},
        },
        {"type": "content_block_stop", "index": 0},
    )


def _responses_notice_content(notice_text: str) -> tuple[_JsonObject, ...]:
    return ({"type": "output_text", "text": notice_text, "annotations": []},)


def _responses_message_item(item_id: str, notice_text: str, status: str) -> _JsonObject:
    content: Final = list(_responses_notice_content(notice_text)) if status == "completed" else []
    return {
        "id": item_id,
        "type": "message",
        "status": status,
        "role": "assistant",
        "content": content,
    }


def _responses_completed_notice_item(item_id: str, notice_text: str) -> _JsonObject:
    return _responses_message_item(item_id=item_id, notice_text=notice_text, status="completed")


def _responses_notice_events(
    item_id: str,
    notice_text: str,
    base_sequence_number: int | None,
) -> tuple[_JsonObject, ...]:
    events: Final[tuple[_JsonObject, ...]] = (
        {
            "type": "response.output_item.added",
            "output_index": 0,
            "item": _responses_message_item(item_id=item_id, notice_text=notice_text, status="in_progress"),
        },
        {
            "type": "response.content_part.added",
            "item_id": item_id,
            "output_index": 0,
            "content_index": 0,
            "part": {"type": "output_text", "text": "", "annotations": []},
        },
        {
            "type": "response.output_text.delta",
            "item_id": item_id,
            "output_index": 0,
            "content_index": 0,
            "delta": notice_text,
            "logprobs": [],
        },
        {
            "type": "response.output_text.done",
            "item_id": item_id,
            "output_index": 0,
            "content_index": 0,
            "text": notice_text,
            "logprobs": [],
        },
        {
            "type": "response.content_part.done",
            "item_id": item_id,
            "output_index": 0,
            "content_index": 0,
            "part": {"type": "output_text", "text": notice_text, "annotations": []},
        },
        {
            "type": "response.output_item.done",
            "output_index": 0,
            "item": _responses_completed_notice_item(item_id=item_id, notice_text=notice_text),
        },
    )
    if base_sequence_number is None:
        return events
    return tuple({**event, "sequence_number": base_sequence_number + offset} for offset, event in enumerate(events))


def _response_mapping_protocol(response: _JsonObject, route_type: str | None) -> _ProtocolKind | None:
    if route_type == "anthropic_messages" and "content" in response:
        return "anthropic"
    if route_type in {"aresponses", "aget_responses", "responses"} and "output" in response:
        return "responses"
    if route_type is None and response.get("object") == "response" and "output" in response:
        return "responses"
    if "choices" in response:
        return "chat"
    return None


def _inject_chat_model_response(response: ModelResponse, notice_text: str) -> ModelResponse:
    if not any(BUDGET_NOTICE_BEGIN_MARKER not in (choice.message.content or "") for choice in response.choices):
        return response
    updated_choices: Final = [
        _inject_chat_model_choice(choice=choice, notice_text=notice_text) for choice in response.choices
    ]
    return response.model_copy(update={"choices": updated_choices})


def _inject_chat_model_choice(choice: Choices, notice_text: str) -> Choices:
    message: Final[Message] = choice.message
    if BUDGET_NOTICE_BEGIN_MARKER in (message.content or ""):
        return choice
    updated_message: Final = message.model_copy(
        update={"content": _prepend_chat_message_content(message.content, notice_text)}
    )
    return choice.model_copy(update={"message": updated_message})


def _inject_responses_model_response(response: ResponsesAPIResponse, notice_text: str) -> ResponsesAPIResponse:
    output_items: Final = (
        _as_list(
            cast(object, response.output)  # cast-ok: output union includes legacy untyped dict entries
        )
        or ()
    )
    if _contains_responses_notice_item(output_items):
        return response
    notice_item: Final = _responses_completed_notice_item(
        item_id=f"{_RESPONSES_NOTICE_ID_PREFIX}{uuid.uuid4().hex}",
        notice_text=notice_text,
    )
    return response.model_copy(update={"output": [notice_item, *output_items]})


def _inject_anthropic_model_response(response: AnthropicResponse, notice_text: str) -> AnthropicResponse:
    if _value_contains_notice(response.content):
        return response
    notice_block: Final = AnthropicResponseContentBlockText(type="text", text=notice_text)
    return response.model_copy(update={"content": [notice_block, *response.content]})


def _inject_anthropic_mapping_response(response: _JsonObject, notice_text: str) -> _JsonObject:
    content: Final = _as_list(response.get("content")) or ()
    if _value_contains_notice(content):
        return response
    return {**response, "content": [{"type": "text", "text": notice_text}, *content]}


def _inject_responses_mapping_response(response: _JsonObject, notice_text: str) -> _JsonObject:
    output_items: Final = _as_list(response.get("output")) or ()
    if _contains_responses_notice_item(output_items):
        return response
    notice_item: Final = _responses_completed_notice_item(
        item_id=f"{_RESPONSES_NOTICE_ID_PREFIX}{uuid.uuid4().hex}",
        notice_text=notice_text,
    )
    return {**response, "output": [notice_item, *output_items]}


def _inject_chat_mapping_response(response: _JsonObject, notice_text: str) -> _JsonObject:
    choices: Final = _as_list(response.get("choices"))
    if not choices:
        return response
    results: Final = tuple(
        _inject_chat_mapping_choice(raw_choice=raw_choice, notice_text=notice_text) for raw_choice in choices
    )
    if not any(changed for _, changed in results):
        return response
    return {**response, "choices": [choice for choice, _ in results]}


def _inject_chat_mapping_choice(raw_choice: object, notice_text: str) -> tuple[object, bool]:
    choice: Final = _as_dict(raw_choice)
    if choice is None:
        return raw_choice, False
    message: Final = _as_dict(choice.get("message"))
    if message is None:
        return raw_choice, False
    content: Final = message.get("content")
    if _value_contains_notice(content):
        return raw_choice, False
    updated_message: Final = {**message, "content": _prepend_chat_text(content, notice_text)}
    return {**choice, "message": updated_message}, True


def _value_contains_notice(value: object) -> bool:
    if isinstance(value, str):
        return BUDGET_NOTICE_BEGIN_MARKER in value
    if isinstance(value, BaseModel):
        return _value_contains_notice(value.model_dump(mode="json"))
    mapping: Final = _as_dict(value)
    if mapping is not None:
        return any(_value_contains_notice(item) for item in mapping.values())
    items: Final = _as_list(value)
    if items is not None:
        return any(_value_contains_notice(item) for item in items)
    return False


def _contains_responses_notice_item(output_items: Sequence[object]) -> bool:
    for item in output_items:
        item_dict = _as_dict(item)
        if item_dict is None:
            continue
        item_id = _as_str(item_dict.get("id"))
        if item_id is not None and item_id.startswith(_RESPONSES_NOTICE_ID_PREFIX):
            return True
    return False


def _contains_item_id(output_items: Sequence[object], item_id: str) -> bool:
    for item in output_items:
        item_dict = _as_dict(item)
        if item_dict is not None and item_dict.get("id") == item_id:
            return True
    return False


def _as_dict(value: object) -> _JsonObject | None:
    if not isinstance(value, dict):
        return None
    raw: Final = cast(dict[object, object], value)  # cast-ok: validate runtime keys below
    if not all(isinstance(key, str) for key in raw):
        return None
    return cast(_JsonObject, raw)  # cast-ok: validated string-keyed JSON-like dict


def _as_list(value: object) -> Sequence[object] | None:
    if not isinstance(value, list):
        return None
    return cast(Sequence[object], value)  # cast-ok: JSON-like list is read-only within this module


def _as_str(value: object) -> str | None:
    return value if isinstance(value, str) else None


def _as_int(value: object) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _has_nonempty_value(value: object) -> bool:
    if value is None or value is False:
        return False
    if isinstance(value, Sized):
        return len(value) > 0
    return True


def _strip_message_collection(value: object) -> tuple[object, bool]:
    messages: Final = _as_list(value)
    if messages is None:
        return value, False
    results: Final = tuple(_strip_assistant_message(item) for item in messages)
    if not any(changed for _, changed in results):
        return value, False
    return [cleaned for cleaned, _ in results if cleaned is not None], True


def _strip_assistant_message(message: object) -> tuple[object | None, bool]:
    message_dict: Final = _as_dict(message)
    if message_dict is None or (_as_str(message_dict.get("role")) or "").lower() != "assistant":
        return message, False
    content: Final = message_dict.get("content")
    if isinstance(content, str):
        cleaned: Final = strip_budget_notice_markup(content)
        if cleaned == content:
            return message, False
        if cleaned:
            return {**message_dict, "content": cleaned}, True
        if _has_preserved_assistant_payload(message_dict):
            return {**message_dict, "content": None}, True
        return None, True
    content_parts: Final = _as_list(content)
    if content_parts is None:
        return message, False
    results: Final = tuple(_strip_content_part(part) for part in content_parts)
    if not any(changed for _, changed in results):
        return message, False
    cleaned_parts: Final = [cleaned for cleaned, _ in results if cleaned is not None]
    if cleaned_parts:
        return {**message_dict, "content": cleaned_parts}, True
    if _has_preserved_assistant_payload(message_dict):
        return {**message_dict, "content": []}, True
    return None, True


def _strip_content_part(part: object) -> tuple[object | None, bool]:
    part_dict: Final = _as_dict(part)
    if part_dict is None or part_dict.get("type") not in _TEXT_CONTENT_PART_TYPES:
        return part, False
    text: Final = _as_str(part_dict.get("text"))
    if text is None:
        return part, False
    cleaned: Final = strip_budget_notice_markup(text)
    if cleaned == text:
        return part, False
    if not cleaned:
        return None, True
    return {**part_dict, "text": cleaned}, True


def _has_preserved_assistant_payload(message: Mapping[str, object]) -> bool:
    return any(_has_nonempty_value(message.get(field)) for field in _PRESERVED_EMPTY_ASSISTANT_FIELDS)
