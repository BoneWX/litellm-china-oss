from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from litellm.proxy._lazy_features import LAZY_FEATURES
from litellm.proxy.code_audit import endpoints


class FakeRepository:
    def __init__(self) -> None:
        self.count_where: list[dict[str, object]] = []

    async def count_runs(self, where: dict[str, object]) -> int:
        self.count_where.append(where)
        return {
            "flagged": 3,
            "blocked": 2,
            "passed": 5,
        }.get(str(where.get("audit_status")), 10)

    async def list_runs(self, where: dict[str, object], *, skip: int, take: int) -> list[object]:
        assert where["audit_status"] == "flagged"
        assert skip == 0
        assert take == 50
        return [
            SimpleNamespace(
                run_id="run-1",
                request_id="request-1",
                guardrail_id="guardrail-1",
                guardrail_name="code-audit",
                started_at=datetime(2026, 11, 30, 8, 0, tzinfo=timezone.utc),
                finished_at=datetime(2026, 11, 30, 8, 0, 1, tzinfo=timezone.utc),
                action="flag",
                audit_status="flagged",
                model="deepseek-flash",
                api_key="hashed-key",
                user_id="user-1",
                user_email="audit@example.com",
                team_id="team-1",
                key_alias="ci-key",
                team_alias="security-team",
                input_type="request",
                stream=False,
                primary_rule_id="dynamic_code_execution",
                primary_severity="high",
                finding_count=2,
                latency_ms=12.5,
            )
        ]

    async def get_run(
        self,
        *,
        request_id: str,
        guardrail_name: str | None = None,
    ) -> object | None:
        rows = await self.list_runs({"audit_status": "flagged"}, skip=0, take=50)
        if guardrail_name is not None:
            assert guardrail_name == "code-audit"
        return rows[0] if rows and request_id == "request-1" else None

    async def list_findings(
        self,
        *,
        request_id: str,
        guardrail_name: str | None = None,
    ) -> list[object]:
        assert request_id == "request-1"
        assert guardrail_name == "code-audit"
        return [
            SimpleNamespace(
                finding_id="finding-1",
                request_id=request_id,
                guardrail_name=guardrail_name,
                rule_id="dynamic_code_execution",
                severity="high",
                category="code_execution",
                location="messages[1].content",
                message="Dynamic code execution can run untrusted input",
                evidence={"message_index": 1, "content_index": 2},
                created_at=datetime(2026, 11, 30, 8, 0, tzinfo=timezone.utc),
            )
        ]


@pytest.mark.asyncio
async def test_overview_reads_code_audit_run_table(monkeypatch: pytest.MonkeyPatch):
    repository = FakeRepository()
    monkeypatch.setattr(endpoints, "_repository", lambda: repository)

    response = await endpoints.code_audit_overview(
        start_date="2026-11-24",
        end_date="2026-11-30",
        guardrail_name="code-audit",
        user_api_key_dict=None,  # pyright: ignore[reportArgumentType]  # auth dependency is bypassed
    )

    assert response.model_dump() == {
        "total_runs": 10,
        "flagged_runs": 3,
        "blocked_runs": 2,
        "passed_runs": 5,
    }
    assert all(where["guardrail_name"] == "code-audit" for where in repository.count_where)


@pytest.mark.asyncio
async def test_runs_return_paginated_code_audit_rows(monkeypatch: pytest.MonkeyPatch):
    repository = FakeRepository()
    monkeypatch.setattr(endpoints, "_repository", lambda: repository)

    response = await endpoints.code_audit_runs(
        start_date="2026-11-24",
        end_date="2026-11-30",
        guardrail_name="code-audit",
        audit_status="flagged",
        page=1,
        page_size=50,
        user_api_key_dict=None,  # pyright: ignore[reportArgumentType]  # auth dependency is bypassed
    )

    assert response.total == 3
    assert response.runs[0].request_id == "request-1"
    assert response.runs[0].user_email == "audit@example.com"
    assert response.runs[0].primary_rule_id == "dynamic_code_execution"


@pytest.mark.asyncio
async def test_run_detail_returns_audit_identity_even_without_spend_log(
    monkeypatch: pytest.MonkeyPatch,
):
    repository = FakeRepository()
    monkeypatch.setattr(endpoints, "_repository", lambda: repository)

    response = await endpoints.code_audit_run_detail(
        request_id="request-1",
        guardrail_name="code-audit",
        user_api_key_dict=None,  # pyright: ignore[reportArgumentType]  # auth dependency is bypassed
    )

    assert response.run.user_id == "user-1"
    assert response.run.user_email == "audit@example.com"
    assert response.run.team_alias == "security-team"
    assert response.findings[0].rule_id == "dynamic_code_execution"
    assert response.findings[0].evidence == {"message_index": 1, "content_index": 2}


def test_code_audit_routes_load_guardrail_lazy_feature():
    guardrails = next(feature for feature in LAZY_FEATURES if feature.name == "guardrails")

    assert guardrails.matches("/code-audit/overview")
