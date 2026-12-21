from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    from litellm.types.proxy.auth.user_api_key_auth import UserAPIKeyAuth


class ResponsesClientWebSocket(Protocol):
    """Client-facing websocket surface used by the Responses API websocket handlers."""

    async def send_text(self, data: str) -> None: ...

    async def receive_text(self) -> str: ...


class ResponsesBackendWebSocket(Protocol):
    """Upstream provider websocket surface used when proxying a native Responses API socket."""

    async def recv(self, decode: bool = ...) -> str | bytes: ...

    async def send(self, message: str) -> None: ...

    async def close(self) -> None: ...


class ResponsesBudgetNoticeTransformer(Protocol):
    def transform_json_event(self, raw_event: str) -> tuple[str, ...]: ...


class ResponsesBudgetNoticeFactory(Protocol):
    async def __call__(
        self,
        user_api_key_dict: UserAPIKeyAuth | None,
    ) -> ResponsesBudgetNoticeTransformer | None: ...


class ResponsesBudgetNoticeFrameSanitizer(Protocol):
    def __call__(self, raw_frame: str) -> str: ...


class PiiGuardrailCallback(Protocol):
    """
    Duck-typed PII guardrail surface consumed by the Responses API websocket handlers.

    Declared structurally so the SDK does not import from the proxy guardrail package.
    """

    def get_pii_settings_from_request_data(self, data: dict[str, object]) -> Mapping[str, object] | None: ...

    async def check_pii(
        self,
        text: str,
        output_parse_pii: bool,
        pii_config: Mapping[str, object] | None,
        request_data: dict[str, object],
    ) -> str: ...


@dataclass(frozen=True, slots=True)
class ResponsesWebSocketRequestDefaults:
    """Deployment-level request parameters merged into every ``response.create`` frame relayed over a native websocket."""

    fill_missing: Mapping[str, object]
    overrides: Mapping[str, object]

    def merged_into(self, request: Mapping[str, object]) -> dict[str, object]:
        return {**self.fill_missing, **request, **self.overrides}
