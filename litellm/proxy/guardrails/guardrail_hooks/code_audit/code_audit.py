import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING, Final, Literal, Optional, cast

from fastapi import HTTPException
from typing_extensions import TypedDict, Unpack

from litellm.integrations.custom_guardrail import (
    CustomGuardrail,
    ModifyResponseException,
    log_guardrail_information,
)
from litellm.litellm_core_utils.prompt_templates.common_utils import convert_content_list_to_str
from litellm.proxy.guardrails.guardrail_hooks.secret_redaction.secret_redaction import SECRET_PATTERNS
from litellm.types.guardrails import GuardrailEventHooks
from litellm.types.llms.openai import AllMessageValues
from litellm.types.proxy.guardrails.guardrail_hooks.base import GuardrailConfigModel
from litellm.types.proxy.guardrails.guardrail_hooks.code_audit import (
    CodeAuditEvidence,
    CodeAuditFinding,
    CodeAuditGuardrailConfigModel,
    CodeAuditMatchEvidence,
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

MAX_EVIDENCE_MATCHES_PER_FINDING: Final = 10
EVIDENCE_CONTEXT_CHARS: Final = 80


@dataclass(frozen=True, slots=True)
class _TextSegment:
    text: str
    location: str
    message_index: int | None
    content_index: int | None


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

    @staticmethod
    def _mask_evidence(text: str) -> str:
        masked = text
        for secret_type, pattern in SECRET_PATTERNS.items():
            masked = pattern.sub(f"[REDACTED:{secret_type.upper()}]", masked)
        return masked

    @classmethod
    def _match_evidence(cls, text: str, match: re.Match[str]) -> CodeAuditMatchEvidence:
        context_start = max(0, match.start() - EVIDENCE_CONTEXT_CHARS)
        context_end = min(len(text), match.end() + EVIDENCE_CONTEXT_CHARS)
        excerpt = text[context_start:context_end]
        if context_start > 0:
            excerpt = f"...{excerpt}"
        if context_end < len(text):
            excerpt = f"{excerpt}..."
        line = text.count("\n", 0, match.start()) + 1
        last_newline = text.rfind("\n", 0, match.start())
        column = match.start() + 1 if last_newline < 0 else match.start() - last_newline
        return {
            "start": match.start(),
            "end": match.end(),
            "line": line,
            "column": column,
            "matched_text": cls._mask_evidence(match.group(0)),
            "excerpt": cls._mask_evidence(excerpt),
        }

    def _findings_for_segment(self, segment: _TextSegment) -> tuple[CodeAuditFinding, ...]:
        findings: list[CodeAuditFinding] = []
        for rule in self.rules:
            matches = list(rule.pattern.finditer(segment.text))
            if not matches:
                continue
            evidence: CodeAuditEvidence = {
                "message_index": segment.message_index,
                "content_index": segment.content_index,
                "occurrence_count": len(matches),
                "matches": tuple(
                    self._match_evidence(segment.text, match) for match in matches[:MAX_EVIDENCE_MATCHES_PER_FINDING]
                ),
            }
            findings.append(
                {
                    "rule_id": rule.rule_id,
                    "severity": rule.severity,
                    "category": rule.category,
                    "message": rule.message,
                    "location": segment.location,
                    "evidence": evidence,
                }
            )
        return tuple(findings)

    @staticmethod
    def _content_segments(content: object, message_index: int) -> tuple[_TextSegment, ...]:
        if isinstance(content, str):
            return (
                (
                    _TextSegment(
                        text=content,
                        location=f"messages[{message_index}].content",
                        message_index=message_index,
                        content_index=None,
                    ),
                )
                if content.strip()
                else ()
            )
        if not isinstance(content, list):
            return ()

        parts: Final = cast(Sequence[object], content)
        segments: Final[list[_TextSegment]] = []  # mutable-ok: preserves content part order
        for content_index, part in enumerate(parts):
            if isinstance(part, str):
                text: object = part
            elif isinstance(part, Mapping):
                part_map: Final = cast(Mapping[str, object], part)
                text = part_map.get("text")
            else:
                text = None
            if isinstance(text, str) and text.strip():
                segments.append(
                    _TextSegment(
                        text=text,
                        location=f"messages[{message_index}].content[{content_index}].text",
                        message_index=message_index,
                        content_index=content_index,
                    )
                )
        return tuple(segments)

    @staticmethod
    def _latest_user_segments(messages: Sequence[AllMessageValues]) -> tuple[_TextSegment, ...]:
        for index in range(len(messages) - 1, -1, -1):
            message = messages[index]
            if message.get("role") != "user":
                continue
            content = message.get("content")
            segments = CodeAuditGuardrail._content_segments(content, index)
            if segments:
                return segments
            converted = convert_content_list_to_str(message=message).strip()
            if converted:
                return (
                    _TextSegment(
                        text=converted,
                        location=f"messages[{index}].content",
                        message_index=index,
                        content_index=None,
                    ),
                )
            return ()
        return ()

    def _texts_to_scan(
        self,
        inputs: GenericGuardrailAPIInputs,
        input_type: Literal["request", "response"],
    ) -> tuple[_TextSegment, ...]:
        if input_type == "request":
            structured_messages: Final = inputs.get("structured_messages")
            if structured_messages:
                return self._latest_user_segments(structured_messages)
        return tuple(
            _TextSegment(
                text=text,
                location=f"texts[{index}]",
                message_index=None,
                content_index=None,
            )
            for index, text in enumerate(inputs.get("texts", []))
        )

    def _record(
        self,
        request_data: dict[str, object],
        input_type: Literal["request", "response"],
        findings: Sequence[CodeAuditFinding],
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
            event_type=GuardrailEventHooks.pre_call if input_type == "request" else GuardrailEventHooks.post_call,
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
        findings: Final[list[CodeAuditFinding]] = []  # mutable-ok: collected per request
        for segment in self._texts_to_scan(inputs, input_type):
            findings.extend(self._findings_for_segment(segment))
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
