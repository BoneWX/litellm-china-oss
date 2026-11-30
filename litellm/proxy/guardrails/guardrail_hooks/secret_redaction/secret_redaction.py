import re
from datetime import datetime
from typing import TYPE_CHECKING, Final, Literal, Optional, cast

from fastapi import HTTPException
from typing_extensions import TypedDict, Unpack

from litellm.integrations.custom_guardrail import (
    CustomGuardrail,
    ModifyResponseException,
    log_guardrail_information,
)
from litellm.types.guardrails import GuardrailEventHooks
from litellm.types.proxy.guardrails.guardrail_hooks.base import GuardrailConfigModel
from litellm.types.proxy.guardrails.guardrail_hooks.secret_redaction import (
    DEFAULT_SECRET_TYPES,
    SecretRedactionFinding,
    SecretRedactionGuardrailConfigModel,
)
from litellm.types.utils import GenericGuardrailAPIInputs, GuardrailStatus

if TYPE_CHECKING:
    from litellm.litellm_core_utils.litellm_logging import Logging as LiteLLMLoggingObj


SECRET_PATTERNS: Final[dict[str, re.Pattern[str]]] = {
    "private_key": re.compile(
        r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z ]*PRIVATE KEY-----"
    ),
    "aws_access_key": re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    "github_token": re.compile(r"\bgh[pousr]_[A-Za-z0-9_]{20,}\b"),
    "google_api_key": re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b"),
    "stripe_secret_key": re.compile(r"\bsk_live_[0-9A-Za-z]{16,}\b"),
    "slack_token": re.compile(r"\bxox[baprs]-[0-9A-Za-z-]{10,}\b"),
    "generic_password": re.compile(
        r"(?i)(?:password|passwd|pwd)\s*[:=]\s*[\"'][^\"'\n]{3,}[\"']"
    ),
}


class _CustomGuardrailOptions(TypedDict, total=False, extra_items=object):
    pass


class SecretRedactionGuardrail(CustomGuardrail):
    records_own_guardrail_information = True

    def __init__(
        self,
        guardrail_name: str,
        action: Literal["redact", "block"] = "redact",
        secret_types: list[str] | None = None,
        event_hook: Literal["pre_call", "post_call", "during_call"] | list[str] | None = None,
        default_on: bool = False,
        **kwargs: Unpack[_CustomGuardrailOptions],
    ) -> None:
        normalized_event_hook: GuardrailEventHooks | list[GuardrailEventHooks] | None = None
        if event_hook is not None:
            normalized_event_hook = (
                [GuardrailEventHooks(hook) for hook in event_hook]
                if isinstance(event_hook, list)
                else GuardrailEventHooks(event_hook)
            )
        super().__init__(
            guardrail_name=guardrail_name,
            supported_event_hooks=[
                GuardrailEventHooks.pre_call,
                GuardrailEventHooks.post_call,
                GuardrailEventHooks.during_call,
            ],
            event_hook=normalized_event_hook or [GuardrailEventHooks.pre_call, GuardrailEventHooks.post_call],
            default_on=default_on,
            **kwargs,
        )
        selected = frozenset(secret_types or DEFAULT_SECRET_TYPES)
        self.action = action
        self.secret_types = tuple(secret_type for secret_type in SECRET_PATTERNS if secret_type in selected)

    @staticmethod
    def get_config_model() -> type[GuardrailConfigModel] | None:
        return SecretRedactionGuardrailConfigModel

    def _redact_value(
        self,
        value: object,
        location: str,
        findings: list[SecretRedactionFinding],
    ) -> object:
        if isinstance(value, str):
            redacted = value
            for secret_type in self.secret_types:
                pattern = SECRET_PATTERNS[secret_type]
                if pattern.search(redacted):
                    findings.append({"kind": secret_type, "location": location, "action": self.action})
                    redacted = pattern.sub(f"[REDACTED:{secret_type.upper()}]", redacted)
            return redacted
        if isinstance(value, list):
            return [
                self._redact_value(item, f"{location}[{index}]", findings)
                for index, item in enumerate(value)
            ]
        if isinstance(value, dict):
            return {
                key: self._redact_value(item, f"{location}.{key}", findings)
                for key, item in value.items()
            }
        return value

    def _record(
        self,
        request_data: dict[str, object],
        input_type: Literal["request", "response"],
        findings: list[SecretRedactionFinding],
        status: GuardrailStatus,
        started_at: datetime,
    ) -> None:
        self.add_standard_logging_guardrail_information_to_request_data(
            guardrail_provider="secret_redaction",
            guardrail_json_response={
                "action": self.action if findings else "allow",
                "input_type": input_type,
                "findings": findings,
            },
            request_data=request_data,
            guardrail_status=status,
            start_time=started_at.timestamp(),
            end_time=datetime.now().timestamp(),
            duration=(datetime.now() - started_at).total_seconds(),
            event_type=GuardrailEventHooks.pre_call
            if input_type == "request"
            else GuardrailEventHooks.post_call,
        )

    @log_guardrail_information
    async def apply_guardrail(
        self,
        inputs: GenericGuardrailAPIInputs,
        request_data: dict[str, object],
        input_type: Literal["request", "response"],
        logging_obj: Optional["LiteLLMLoggingObj"] = None,
    ) -> GenericGuardrailAPIInputs:
        started_at: Final = datetime.now()
        findings: Final[list[SecretRedactionFinding]] = []
        status: GuardrailStatus = "success"
        try:
            modified: Final = cast(
                GenericGuardrailAPIInputs,
                self._redact_value(dict(inputs), "inputs", findings),
            )
            if findings:
                status = "guardrail_flagged"
                if self.action == "block":
                    status = "guardrail_intervened"
                    reason = "Sensitive credentials detected"
                    if input_type == "request":
                        self.raise_passthrough_exception(
                            violation_message=reason,
                            request_data=request_data,
                            detection_info={"findings": findings},
                        )
                    raise HTTPException(
                        status_code=400,
                        detail={"error": reason, "guardrail": self.guardrail_name, "findings": findings},
                    )
            return modified
        except (HTTPException, ModifyResponseException):
            status = "guardrail_intervened"
            raise
        except Exception:
            status = "guardrail_failed_to_respond"
            raise
        finally:
            self._record(
                request_data=request_data,
                input_type=input_type,
                findings=findings,
                status=status,
                started_at=started_at,
            )
