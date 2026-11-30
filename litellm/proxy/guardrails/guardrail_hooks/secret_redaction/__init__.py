from typing import TYPE_CHECKING, Final, Literal

from litellm.types.guardrails import SupportedGuardrailIntegrations

from .secret_redaction import SecretRedactionGuardrail

if TYPE_CHECKING:
    from litellm.types.guardrails import Guardrail, LitellmParams


def initialize_guardrail(
    litellm_params: "LitellmParams",
    guardrail: "Guardrail",
) -> SecretRedactionGuardrail:
    import litellm

    guardrail_name: Final = guardrail.get("guardrail_name")
    if not guardrail_name:
        raise ValueError("Secret Redaction guardrail requires a guardrail_name")
    raw_params: Final = guardrail.get("litellm_params")
    action: Final[Literal["redact", "block"]] = getattr(
        litellm_params,
        "secret_redaction_action",
        raw_params.get("secret_redaction_action") if isinstance(raw_params, dict) else "redact",
    )
    secret_types: Final = getattr(
        litellm_params,
        "secret_types",
        raw_params.get("secret_types") if isinstance(raw_params, dict) else None,
    )
    instance: Final = SecretRedactionGuardrail(
        guardrail_name=guardrail_name,
        action=action,
        secret_types=secret_types,
        event_hook=litellm_params.mode or ["pre_call", "post_call"],
        default_on=litellm_params.default_on,
    )
    litellm.logging_callback_manager.add_litellm_callback(instance)
    return instance


guardrail_initializer_registry: Final = {
    SupportedGuardrailIntegrations.SECRET_REDACTION.value: initialize_guardrail,
}

guardrail_class_registry: Final = {
    SupportedGuardrailIntegrations.SECRET_REDACTION.value: SecretRedactionGuardrail,
}

__all__ = ["SecretRedactionGuardrail", "initialize_guardrail"]
