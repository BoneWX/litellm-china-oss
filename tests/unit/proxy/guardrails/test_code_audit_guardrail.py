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
    finding = info["guardrail_response"]["findings"][0]
    assert finding["rule_id"] == "dynamic_code_execution"
    assert finding["evidence"].get("message_index") is None
    assert finding["evidence"]["occurrence_count"] == 1
    assert finding["evidence"]["matches"][0]["line"] == 2
    assert finding["evidence"]["matches"][0]["column"] == 12
    assert finding["evidence"]["matches"][0]["matched_text"] == "eval("


@pytest.mark.asyncio
async def test_code_audit_only_scans_latest_user_message():
    request_data = {"metadata": {}}
    guardrail = CodeAuditGuardrail(guardrail_name="code-audit", action="flag")

    result = await guardrail.apply_guardrail(
        inputs={
            "texts": ["return eval(previous_input)", "def add(left, right):\n    return left + right"],
            "structured_messages": [
                {"role": "system", "content": "return eval(system_prompt)"},
                {"role": "user", "content": "return eval(previous_input)"},
                {"role": "assistant", "content": "return eval(assistant_history)"},
                {"role": "tool", "content": "return eval(tool_history)"},
                {"role": "user", "content": "def add(left, right):\n    return left + right"},
            ],
            "model": "test-model",
        },
        request_data=request_data,
        input_type="request",
    )

    assert result["texts"][1] == "def add(left, right):\n    return left + right"
    info = request_data["metadata"]["standard_logging_guardrail_information"][0]
    assert info["guardrail_status"] == "success"
    assert info["guardrail_response"]["findings"] == []


@pytest.mark.asyncio
async def test_code_audit_flags_latest_user_message_when_older_turns_are_clean():
    request_data = {"metadata": {}}
    guardrail = CodeAuditGuardrail(guardrail_name="code-audit", action="flag")

    await guardrail.apply_guardrail(
        inputs={
            "texts": ["eval(previous_request)", "print('hello')"],
            "structured_messages": [
                {"role": "user", "content": "print('hello')"},
                {"role": "assistant", "content": "Hello."},
                {"role": "user", "content": "eval(latest_request)"},
            ],
            "model": "test-model",
        },
        request_data=request_data,
        input_type="request",
    )

    info = request_data["metadata"]["standard_logging_guardrail_information"][0]
    assert info["guardrail_status"] == "guardrail_flagged"
    assert info["guardrail_response"]["findings"][0]["rule_id"] == "dynamic_code_execution"
    assert info["guardrail_response"]["findings"][0]["location"] == "messages[2].content"


@pytest.mark.asyncio
async def test_code_audit_identifies_latest_user_content_part_and_multiple_matches():
    request_data = {"metadata": {}}
    guardrail = CodeAuditGuardrail(guardrail_name="code-audit", action="flag")
    code = 'value = eval(first)\nother = eval(second)\npassword = "server-secret"'

    await guardrail.apply_guardrail(
        inputs={
            "texts": ["clean fallback"],
            "structured_messages": [
                {
                    "role": "user",
                    "content": [
                        {"type": "input_text", "text": "clean"},
                        {"type": "input_text", "text": code},
                    ],
                }
            ],
            "model": "test-model",
        },
        request_data=request_data,
        input_type="request",
    )

    finding = request_data["metadata"]["standard_logging_guardrail_information"][0]["guardrail_response"]["findings"][0]
    evidence = finding["evidence"]
    assert finding["location"] == "messages[0].content[1].text"
    assert evidence["message_index"] == 0
    assert evidence["content_index"] == 1
    assert evidence["occurrence_count"] == 2
    assert len(evidence["matches"]) == 2
    assert evidence["matches"][0]["line"] == 1
    assert evidence["matches"][0]["column"] == 9
    assert evidence["matches"][1]["line"] == 2
    assert "server-secret" not in evidence["matches"][0]["excerpt"]
    assert "[REDACTED:GENERIC_PASSWORD]" in evidence["matches"][0]["excerpt"]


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
