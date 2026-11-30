from typing import Final, Literal, TypedDict

from pydantic import Field

from .base import GuardrailConfigModel

CODE_AUDIT_RULE_IDS: Final[tuple[str, ...]] = (
    "dynamic_code_execution",
    "shell_execution",
    "unsafe_deserialization",
    "tls_verification_disabled",
    "possible_sql_injection",
)


class CodeAuditFinding(TypedDict, total=False):
    rule_id: str
    severity: Literal["medium", "high"]
    category: str
    message: str
    location: str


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
