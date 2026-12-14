from typing import cast

import pytest

from litellm.proxy.guardrails.product_policy import (
    PRODUCT_GUARDRAIL_PROVIDERS,
    is_product_guardrail_provider,
    require_product_guardrail_provider,
)
from litellm.types.guardrails import Guardrail


def _guardrail(provider: object) -> Guardrail:
    return cast(
        Guardrail,
        {
            "guardrail_name": "test-guardrail",
            "litellm_params": {"guardrail": provider, "mode": "pre_call"},
        },
    )


@pytest.mark.parametrize("provider", ["litellm_content_filter", "llm_as_a_judge", "my_company.guardrails.PolicyGuard"])
def test_product_guardrail_provider_accepts_built_in_and_custom_providers(provider: str) -> None:
    require_product_guardrail_provider(_guardrail(provider))


@pytest.mark.parametrize("provider", ["bedrock", "lakera_v2", "presidio", "decision_model"])
def test_product_guardrail_provider_rejects_partner_providers(provider: str) -> None:
    with pytest.raises(ValueError, match="not supported by this gateway"):
        require_product_guardrail_provider(_guardrail(provider))


def test_product_guardrail_policy_removes_decision_model() -> None:
    assert "llm_as_a_judge" in PRODUCT_GUARDRAIL_PROVIDERS
    assert is_product_guardrail_provider("llm_as_a_judge")
    assert "decision_model" not in PRODUCT_GUARDRAIL_PROVIDERS
    assert not is_product_guardrail_provider("decision_model")
