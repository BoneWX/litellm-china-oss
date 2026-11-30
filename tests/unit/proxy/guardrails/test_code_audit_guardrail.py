import pytest

from litellm.proxy.guardrails.guardrail_hooks.code_audit.code_audit import CodeAuditGuardrail
from litellm.proxy.guardrails.guardrail_hooks.secret_redaction.secret_redaction import (
    SecretRedactionGuardrail,
)


@pytest.mark.asyncio
async def test_code_audit_flags_risky_code_and_records_findings():
    request_data = {"metadata": {}}
    guardrail = CodeAuditGuardrail(guardrail_name="code-audit", action="flag")

    result = await guardrail.apply_guardrail(
        inputs={"texts": ["def run(command):\n    return eval(command)"], "model": "test-model"},
        request_data=request_data,
        input_type="request",
    )

    assert result["texts"] == ["def run(command):\n    return eval(command)"]
    info = request_data["metadata"]["standard_logging_guardrail_information"][0]
    assert info["guardrail_provider"] == "code_audit"
    assert info["guardrail_status"] == "guardrail_flagged"
    assert info["guardrail_response"]["findings"][0]["rule_id"] == "dynamic_code_execution"


@pytest.mark.asyncio
async def test_secret_redaction_replaces_secret_and_records_redaction():
    secret = "AKIA1234567890ABCDEF"
    request_data = {"metadata": {}}
    guardrail = SecretRedactionGuardrail(guardrail_name="secret-redaction")

    result = await guardrail.apply_guardrail(
        inputs={"texts": [f'aws_key = "{secret}"'], "model": "test-model"},
        request_data=request_data,
        input_type="request",
    )

    assert secret not in result["texts"][0]
    assert "[REDACTED:AWS_ACCESS_KEY]" in result["texts"][0]
    info = request_data["metadata"]["standard_logging_guardrail_information"][0]
    assert info["guardrail_provider"] == "secret_redaction"
    assert info["guardrail_status"] == "guardrail_flagged"
    assert info["guardrail_response"]["findings"][0]["kind"] == "aws_access_key"


@pytest.mark.asyncio
async def test_secret_redaction_does_not_redact_generic_password_by_default():
    request_data = {"metadata": {}}
    guardrail = SecretRedactionGuardrail(guardrail_name="secret-redaction")
    code = 'password = "server-password"'

    result = await guardrail.apply_guardrail(
        inputs={"texts": [code], "model": "test-model"},
        request_data=request_data,
        input_type="request",
    )

    assert result["texts"] == [code]
    info = request_data["metadata"]["standard_logging_guardrail_information"][0]
    assert info["guardrail_status"] == "success"
