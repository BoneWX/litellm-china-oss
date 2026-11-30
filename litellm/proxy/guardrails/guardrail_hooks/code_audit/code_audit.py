import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING, Final, Literal, Optional

from fastapi import HTTPException
from typing_extensions import TypedDict, Unpack

from litellm.integrations.custom_guardrail import (
    CustomGuardrail,
    ModifyResponseException,
    log_guardrail_information,
)
from litellm.litellm_core_utils.prompt_templates.common_utils import convert_content_list_to_str
from litellm.types.guardrails import GuardrailEventHooks
from litellm.types.llms.openai import AllMessageValues
from litellm.types.proxy.guardrails.guardrail_hooks.base import GuardrailConfigModel
from litellm.types.proxy.guardrails.guardrail_hooks.code_audit import (
    CodeAuditFinding,
    CodeAuditGuardrailConfigModel,
)
from litellm.types.utils import GenericGuardrailAPIInputs, GuardrailStatus

if TYPE_CHECKING:
    from litellm.litellm_core_utils.litellm_logging import Logging as LiteLLMLoggingObj


@dataclass(frozen=True, slots=True)
class CodeRiskRule:
    rule_id: str
    severity: Literal["medium", "high"]
    category: str
    message: str
    pattern: re.Pattern[str]


class _CustomGuardrailOptions(TypedDict, total=False, extra_items=object):
    pass


CODE_RISK_RULES: Final[tuple[CodeRiskRule, ...]] = (
    CodeRiskRule(
        "dynamic_code_execution",
        "high",
        "code_execution",
        "Dynamic code execution can run untrusted input",
        re.compile(r"\b(eval|exec)\s*\(|new\s+Function\s*\(|Runtime\.getRuntime\(\)\.exec"),
    ),
    CodeRiskRule(
        "shell_execution",
        "high",
        "command_injection",
        "Shell execution can expose the host to command injection",
        re.compile(r"shell\s*=\s*True|os\.system\s*\(|child_process\.(exec|spawn)\s*\("),
    ),
    CodeRiskRule(
        "unsafe_deserialization",
        "high",
        "deserialization",
        "Unsafe deserialization can execute attacker-controlled content",
        re.compile(r"pickle\.loads\s*\(|yaml\.load\s*\(|ObjectInputStream|readObject\s*\("),
    ),
    CodeRiskRule(
        "tls_verification_disabled",
        "medium",
        "transport_security",
        "TLS certificate verification is disabled",
        re.compile(r"verify\s*=\s*False|rejectUnauthorized\s*:\s*false|InsecureSkipVerify\s*:\s*true"),
    ),
    CodeRiskRule(
        "possible_sql_injection",
        "high",
        "sql_injection",
        "SQL query is assembled from dynamic input",
        re.compile(r"(?i)(?:execute|query)\s*\(\s*(?:f[\"']|[\"'][^\"']*[\"']\s*\+)"),
    ),
)


class CodeAuditGuardrail(CustomGuardrail):
    records_own_guardrail_information = True

    def __init__(
        self,
        guardrail_name: str,
        action: Literal["flag", "block"] = "flag",
        enabled_rules: list[str] | None = None,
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
        selected = frozenset(enabled_rules or (rule.rule_id for rule in CODE_RISK_RULES))
        self.action = action
        self.rules = tuple(rule for rule in CODE_RISK_RULES if rule.rule_id in selected)

    @staticmethod
    def get_config_model() -> type[GuardrailConfigModel] | None:
        return CodeAuditGuardrailConfigModel

    @staticmethod
    def _detect_language(text: str) -> str:
        if re.search(r"(^|\n)\s*(def|import|from)\s+", text):
            return "python"
        if re.search(r"\b(function|const|let|=>|interface)\b", text):
            return "javascript"
        if re.search(r"\bfunc\s+\w+\s*\(", text):
            return "go"
        if re.search(r"\b(public|private|protected)\s+(static\s+)?(class|void|String)\b", text):
            return "java"
        return "unknown"

    def _findings_for_text(self, text: str, location: str) -> list[CodeAuditFinding]:
        return [
            {
                "rule_id": rule.rule_id,
                "severity": rule.severity,
                "category": rule.category,
                "message": rule.message,
                "location": location,
            }
            for rule in self.rules
            if rule.pattern.search(text)
        ]

    @staticmethod
    def _latest_user_text(messages: Sequence[AllMessageValues]) -> tuple[str, int] | None:
        for index in range(len(messages) - 1, -1, -1):
            message = messages[index]
            if message.get("role") != "user":
                continue
            text = convert_content_list_to_str(message=message).strip()
            if text:
                return text, index
        return None

    def _texts_to_scan(
        self,
        inputs: GenericGuardrailAPIInputs,
        input_type: Literal["request", "response"],
    ) -> list[tuple[str, str]]:
        if input_type == "request":
            structured_messages = inputs.get("structured_messages")
            if structured_messages:
                latest_user = self._latest_user_text(structured_messages)
                if latest_user is None:
                    return []
                text, index = latest_user
                return [(text, f"messages[{index}].content")]
        return [(text, f"texts[{index}]") for index, text in enumerate(inputs.get("texts", []))]

    def _record(
        self,
        request_data: dict[str, object],
        input_type: Literal["request", "response"],
        findings: list[CodeAuditFinding],
        status: GuardrailStatus,
        started_at: datetime,
    ) -> None:
        action = "block" if status == "guardrail_intervened" else "flag" if findings else "allow"
        self.add_standard_logging_guardrail_information_to_request_data(
            guardrail_provider="code_audit",
            guardrail_json_response={
                "action": action,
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
        findings: Final[list[CodeAuditFinding]] = [
            finding
            for text, location in self._texts_to_scan(inputs, input_type)
            for finding in self._findings_for_text(text, location)
        ]
        status: GuardrailStatus = "guardrail_flagged" if findings else "success"
        try:
            if findings and self.action == "block":
                status = "guardrail_intervened"
                reason = "Code audit blocked a high-risk request"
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
            return inputs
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
