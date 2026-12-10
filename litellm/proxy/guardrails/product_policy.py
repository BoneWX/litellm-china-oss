from collections.abc import Mapping
from typing import Final

from litellm.types.guardrails import Guardrail

PRODUCT_GUARDRAIL_PROVIDERS: Final[frozenset[str]] = frozenset(
    {
        "block_code_execution",
        "code_audit",
        "custom_code",
        "decision_model",
        "generic_guardrail_api",
        "hide-secrets",
        "litellm_content_filter",
        "llm_as_a_judge",
        "mcp_end_user_permission",
        "mcp_jwt_signer",
        "mcp_security",
        "secret_redaction",
        "tool_permission",
        "tool_policy",
        "unified_guardrail",
    }
)


def is_product_guardrail_provider(provider: object) -> bool:
    return isinstance(provider, str) and (provider in PRODUCT_GUARDRAIL_PROVIDERS or "." in provider)


def get_guardrail_provider(guardrail: Guardrail) -> object:
    params = guardrail.get("litellm_params")
    if isinstance(params, Mapping):
        return params.get("guardrail")
    return getattr(params, "guardrail", None)


def require_product_guardrail_provider(guardrail: Guardrail) -> None:
    provider = get_guardrail_provider(guardrail)
    if not is_product_guardrail_provider(provider):
        raise ValueError(f"Guardrail provider {provider!r} is not supported by this gateway")
