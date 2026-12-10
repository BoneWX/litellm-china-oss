import pytest

from litellm.proxy.guardrails.guardrail_hooks.custom_code.custom_code_guardrail import (
    CustomCodeCompilationError,
)
from litellm.proxy.guardrails.guardrail_registry import IN_MEMORY_GUARDRAIL_HANDLER, InMemoryGuardrailHandler
from litellm.proxy.guardrails.init_guardrails import init_guardrails_v2


def _guardrail(name: str, **params: object) -> dict[str, object]:
    return {
        "guardrail_name": name,
        "litellm_params": {"guardrail": "tool_permission", "mode": "pre_call", **params},
    }


def test_initialize_guardrail_preserves_guardrail_info() -> None:
    handler = InMemoryGuardrailHandler()
    guardrail = {
        **_guardrail("tool-policy"),
        "guardrail_info": {"type": "tools", "description": "limits tools"},
    }

    result = handler.initialize_guardrail(guardrail=guardrail)

    assert result is not None
    assert result["guardrail_info"] == {"type": "tools", "description": "limits tools"}
    assert handler.IN_MEMORY_GUARDRAILS[result["guardrail_id"]]["guardrail_info"] == {
        "type": "tools",
        "description": "limits tools",
    }


@pytest.mark.parametrize("field", ["run_in_parallel", "scan_raw_request"])
@pytest.mark.parametrize(("configured", "expected"), [(True, True), (False, False), (None, False)])
def test_initialize_guardrail_applies_execution_flags(field: str, configured: bool | None, expected: bool) -> None:
    params = {} if configured is None else {field: configured}
    handler = InMemoryGuardrailHandler()

    result = handler.initialize_guardrail(guardrail=_guardrail("tool-policy", **params))

    assert result is not None
    callback = handler.guardrail_id_to_custom_guardrail[result["guardrail_id"]]
    assert getattr(callback, field) is expected


def test_init_guardrails_v2_skips_removed_partner_provider() -> None:
    IN_MEMORY_GUARDRAIL_HANDLER.IN_MEMORY_GUARDRAILS.clear()
    IN_MEMORY_GUARDRAIL_HANDLER.guardrail_id_to_custom_guardrail.clear()

    init_guardrails_v2(
        all_guardrails=[
            _guardrail("removed-partner", **{"guardrail": "bedrock", "guardrailIdentifier": "gr-1"}),
            _guardrail("supported-tool-policy"),
        ]
    )

    names = {guardrail["guardrail_name"] for guardrail in IN_MEMORY_GUARDRAIL_HANDLER.IN_MEMORY_GUARDRAILS.values()}
    assert names == {"supported-tool-policy"}


def test_init_guardrails_v2_stops_boot_when_custom_code_does_not_compile() -> None:
    IN_MEMORY_GUARDRAIL_HANDLER.IN_MEMORY_GUARDRAILS.clear()
    IN_MEMORY_GUARDRAIL_HANDLER.guardrail_id_to_custom_guardrail.clear()

    with pytest.raises(CustomCodeCompilationError, match="apply_guardrail"):
        init_guardrails_v2(
            all_guardrails=[
                {
                    "guardrail_name": "custom-code-without-apply-guardrail",
                    "litellm_params": {
                        "guardrail": "custom_code",
                        "mode": "pre_call",
                        "custom_code": "x = 1\n",
                    },
                }
            ]
        )
