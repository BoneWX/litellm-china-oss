from datetime import datetime, timezone

import pytest

from litellm.proxy.code_audit.writer import CodeAuditWriter
from litellm.repositories.code_audit_repository import (
    CodeAuditFindingRecord,
    CodeAuditRunRecord,
)


def _payload() -> dict[str, object]:
    return {
        "id": "request-1",
        "model": "deepseek-flash",
        "stream": False,
        "startTime": 1_700_000_000.0,
        "endTime": 1_700_000_001.0,
        "metadata": {
            "user_api_key_hash": "hashed-key",
            "user_api_key_user_id": "user-1",
            "user_api_key_user_email": "audit@example.com",
            "user_api_key_team_id": "team-1",
            "user_api_key_alias": "ci-key",
            "user_api_key_team_alias": "security-team",
        },
        "guardrail_information": [
            {
                "guardrail_name": "code-audit",
                "guardrail_provider": "code_audit",
                "guardrail_status": "guardrail_flagged",
                "duration": 0.125,
                "guardrail_response": {
                    "action": "flag",
                    "input_type": "request",
                    "findings": [
                        {
                            "rule_id": "dynamic_code_execution",
                            "severity": "high",
                            "category": "code_execution",
                            "location": "messages[2].content",
                            "message": "Dynamic code execution can run untrusted input",
                            "evidence": {
                                "message_index": 2,
                                "content_index": None,
                                "occurrence_count": 1,
                                "matches": [],
                            },
                        },
                        {
                            "rule_id": "dynamic_code_execution",
                            "severity": "high",
                            "category": "code_execution",
                            "location": "messages[2].content",
                            "message": "duplicate",
                        },
                    ],
                },
            }
        ],
    }


def test_extract_results_normalizes_run_and_deduplicates_findings():
    fallback = datetime(2026, 11, 30, tzinfo=timezone.utc)

    results = CodeAuditWriter.extract_results(_payload(), fallback_finished_at=fallback)

    assert len(results) == 1
    run, findings = results[0]
    assert run["request_id"] == "request-1"
    assert run["guardrail_name"] == "code-audit"
    assert run["action"] == "flag"
    assert run["audit_status"] == "flagged"
    assert run["finding_count"] == 1
    assert run["primary_rule_id"] == "dynamic_code_execution"
    assert run["latency_ms"] == 125.0
    assert run["user_id"] == "user-1"
    assert run["user_email"] == "audit@example.com"
    assert run["team_id"] == "team-1"
    assert run["key_alias"] == "ci-key"
    assert run["team_alias"] == "security-team"
    assert findings == [
        {
            "rule_id": "dynamic_code_execution",
            "severity": "high",
            "category": "code_execution",
            "location": "messages[2].content",
            "message": "Dynamic code execution can run untrusted input",
            "evidence": {
                "message_index": 2,
                "content_index": None,
                "occurrence_count": 1,
                "matches": [],
            },
        }
    ]


def test_extract_results_ignores_other_guardrails():
    payload = _payload()
    payload["guardrail_information"] = [
        {
            "guardrail_name": "secret-redaction",
            "guardrail_provider": "secret_redaction",
            "guardrail_status": "guardrail_flagged",
            "guardrail_response": {"action": "redact", "findings": []},
        }
    ]

    assert (
        CodeAuditWriter.extract_results(
            payload,
            fallback_finished_at=datetime(2026, 11, 30, tzinfo=timezone.utc),
        )
        == []
    )


@pytest.mark.asyncio
async def test_writer_persists_extracted_result():
    class Repository:
        def __init__(self) -> None:
            self.calls: list[tuple[CodeAuditRunRecord, list[CodeAuditFindingRecord]]] = []

        async def store_result(
            self,
            run: CodeAuditRunRecord,
            findings: list[CodeAuditFindingRecord],
        ) -> object:
            self.calls.append((run, findings))
            return object()

    repository = Repository()
    writer = CodeAuditWriter(repository)  # pyright: ignore[reportArgumentType]  # structural test double

    await writer._persist(  # pyright: ignore[reportPrivateUsage]
        {"standard_logging_object": _payload()},
        finished_at=datetime(2026, 11, 30, tzinfo=timezone.utc),
    )

    assert len(repository.calls) == 1
    assert repository.calls[0][0]["request_id"] == "request-1"
    assert len(repository.calls[0][1]) == 1
