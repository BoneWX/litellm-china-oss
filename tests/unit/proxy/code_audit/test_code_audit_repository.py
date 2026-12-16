from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from litellm.repositories.code_audit_repository import CodeAuditRepository


class FakeRunTable:
    def __init__(self) -> None:
        self.upserts: list[dict[str, object]] = []
        self.find_unique_where: dict[str, object] | None = None
        self.find_many_calls: list[dict[str, object]] = []

    async def upsert(self, *, where: dict[str, object], data: dict[str, object]) -> object:
        self.upserts.append({"where": where, "data": data})
        return SimpleNamespace(run_id="run-1")

    async def find_unique(self, *, where: dict[str, object]) -> object | None:
        self.find_unique_where = where
        return SimpleNamespace(run_id="run-1", request_id="request-1")

    async def find_many(
        self,
        *,
        where: dict[str, object],
        order: dict[str, str],
        take: int,
    ) -> list[object]:
        self.find_many_calls.append({"where": where, "order": order, "take": take})
        return [SimpleNamespace(run_id="run-latest", request_id="request-1")]


class FakeFindingTable:
    def __init__(self) -> None:
        self.upserts: list[dict[str, object]] = []

    async def upsert(self, *, where: dict[str, object], data: dict[str, object]) -> object:
        self.upserts.append({"where": where, "data": data})
        return object()


@pytest.mark.asyncio
async def test_store_result_upserts_run_and_findings_idempotently():
    run_table = FakeRunTable()
    finding_table = FakeFindingTable()
    prisma = SimpleNamespace(
        db=SimpleNamespace(
            litellm_codeauditrun=run_table,
            litellm_codeauditfinding=finding_table,
        )
    )
    repository = CodeAuditRepository(prisma)
    run = {
        "request_id": "request-1",
        "guardrail_name": "code-audit",
        "action": "flag",
        "audit_status": "flagged",
        "input_type": "request",
        "finding_count": 1,
        "started_at": datetime(2026, 11, 30, tzinfo=timezone.utc),
    }
    findings = [
        {
            "rule_id": "dynamic_code_execution",
            "severity": "high",
            "category": "code_execution",
            "location": "messages[1].content",
            "message": "Dynamic code execution can run untrusted input",
            "evidence": {"message_index": 1},
        }
    ]

    await repository.store_result(run, findings)  # pyright: ignore[reportArgumentType]  # minimal typed fixture

    assert run_table.upserts[0]["where"] == {
        "request_id_guardrail_name": {
            "request_id": "request-1",
            "guardrail_name": "code-audit",
        }
    }
    assert finding_table.upserts[0]["where"] == {
        "run_id_rule_id_location": {
            "run_id": "run-1",
            "rule_id": "dynamic_code_execution",
            "location": "messages[1].content",
        }
    }
    assert finding_table.upserts[0]["data"]["create"]["request_id"] == "request-1"
    assert finding_table.upserts[0]["data"]["create"]["evidence"] == {"message_index": 1}


@pytest.mark.asyncio
async def test_get_run_prefers_guardrail_identity_and_falls_back_to_latest():
    run_table = FakeRunTable()
    prisma = SimpleNamespace(
        db=SimpleNamespace(
            litellm_codeauditrun=run_table,
            litellm_codeauditfinding=FakeFindingTable(),
        )
    )
    repository = CodeAuditRepository(prisma)

    selected = await repository.get_run(request_id="request-1", guardrail_name="code-audit")
    latest = await repository.get_run(request_id="request-1")

    assert selected is not None
    assert run_table.find_unique_where == {
        "request_id_guardrail_name": {
            "request_id": "request-1",
            "guardrail_name": "code-audit",
        }
    }
    assert latest is not None
    assert run_table.find_many_calls == [
        {
            "where": {"request_id": "request-1"},
            "order": {"started_at": "desc"},
            "take": 1,
        }
    ]
