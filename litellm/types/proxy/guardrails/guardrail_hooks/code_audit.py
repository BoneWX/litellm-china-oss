from typing import Final, Literal

from pydantic import Field
from typing_extensions import ReadOnly, TypedDict

from .base import GuardrailConfigModel

CODE_AUDIT_RULE_IDS: Final[tuple[str, ...]] = (
    "dynamic_code_execution",
    "shell_execution",
    "unsafe_deserialization",
    "tls_verification_disabled",
    "possible_sql_injection",
)


class CodeAuditMatchEvidence(TypedDict):
    start: ReadOnly[int]
    end: ReadOnly[int]
    line: ReadOnly[int]
    column: ReadOnly[int]
    matched_text: ReadOnly[str]
    excerpt: ReadOnly[str]


class CodeAuditEvidence(TypedDict, total=False):
    message_index: ReadOnly[int | None]
    content_index: ReadOnly[int | None]
    occurrence_count: ReadOnly[int]
    matches: ReadOnly[tuple[CodeAuditMatchEvidence, ...]]


class CodeAuditFinding(TypedDict, total=False):
    rule_id: ReadOnly[str]
    severity: ReadOnly[Literal["medium", "high"]]
    category: ReadOnly[str]
    message: ReadOnly[str]
    location: ReadOnly[str]
    evidence: ReadOnly[CodeAuditEvidence]


class CodeAuditGuardrailConfigModel(GuardrailConfigModel):
    code_audit_action: Literal["flag", "block"] = Field(
        default="flag",
        description="Flag risky code while allowing the model to audit it, or block the request.",
    )
    enabled_rules: list[str] | None = Field(
        default=None,
        description="Risk rules to run. Empty or null enables every built-in rule.",
        json_schema_extra={"ui_type": "multiselect", "options": list(CODE_AUDIT_RULE_IDS)},
    )

    @staticmethod
    def ui_friendly_name() -> str:
        return "Code Audit"
