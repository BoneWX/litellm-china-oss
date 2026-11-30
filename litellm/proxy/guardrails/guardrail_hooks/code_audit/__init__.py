from typing import TYPE_CHECKING, Final, Literal

from litellm.types.guardrails import SupportedGuardrailIntegrations

from .code_audit import CodeAuditGuardrail

if TYPE_CHECKING:
    from litellm.types.guardrails import Guardrail, LitellmParams


def initialize_guardrail(
    litellm_params: "LitellmParams",
    guardrail: "Guardrail",
) -> CodeAuditGuardrail:
    import litellm

    guardrail_name: Final = guardrail.get("guardrail_name")
    if not guardrail_name:
        raise ValueError("Code Audit guardrail requires a guardrail_name")
    raw_params: Final = guardrail.get("litellm_params")
    action: Final[Literal["flag", "block"]] = getattr(
        litellm_params,
        "code_audit_action",
        raw_params.get("code_audit_action") if isinstance(raw_params, dict) else "flag",
    )
    enabled_rules: Final = getattr(
        litellm_params,
        "enabled_rules",
        raw_params.get("enabled_rules") if isinstance(raw_params, dict) else None,
    )
    instance: Final = CodeAuditGuardrail(
        guardrail_name=guardrail_name,
        action=action,
        enabled_rules=enabled_rules,
        event_hook=litellm_params.mode or ["pre_call", "post_call"],
        default_on=litellm_params.default_on,
    )
    litellm.logging_callback_manager.add_litellm_callback(instance)
    return instance


guardrail_initializer_registry: Final = {
    SupportedGuardrailIntegrations.CODE_AUDIT.value: initialize_guardrail,
}

guardrail_class_registry: Final = {
    SupportedGuardrailIntegrations.CODE_AUDIT.value: CodeAuditGuardrail,
}

__all__ = ["CodeAuditGuardrail", "initialize_guardrail"]
