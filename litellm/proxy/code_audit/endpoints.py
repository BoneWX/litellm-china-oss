from datetime import date, datetime, time, timedelta, timezone
from typing import Final

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel

from litellm.proxy._types import UserAPIKeyAuth
from litellm.proxy.auth.user_api_key_auth import user_api_key_auth
from litellm.repositories.code_audit_repository import CodeAuditRepository

router: Final = APIRouter()


class CodeAuditOverviewResponse(BaseModel):
    total_runs: int
    flagged_runs: int
    blocked_runs: int
    passed_runs: int


class CodeAuditRunItem(BaseModel):
    request_id: str
    guardrail_name: str
    timestamp: datetime
    action: str
    audit_status: str
    model: str | None = None
    user_id: str | None = None
    user_email: str | None = None
    team_id: str | None = None
    key_alias: str | None = None
    team_alias: str | None = None
    primary_rule_id: str | None = None
    primary_severity: str | None = None
    finding_count: int = 0
    latency_ms: float | None = None


class CodeAuditRunDetail(CodeAuditRunItem):
    run_id: str
    guardrail_id: str | None = None
    api_key: str | None = None
    input_type: str
    stream: bool | None = None
    finished_at: datetime | None = None


class CodeAuditRunsResponse(BaseModel):
    runs: list[CodeAuditRunItem]
    total: int
    page: int
    page_size: int


class CodeAuditFindingItem(BaseModel):
    finding_id: str
    request_id: str
    guardrail_name: str
    rule_id: str
    severity: str
    category: str
    location: str
    message: str | None = None
    evidence: dict[str, object] | None = None
    created_at: datetime


class CodeAuditFindingsResponse(BaseModel):
    findings: list[CodeAuditFindingItem]


class CodeAuditRunDetailResponse(BaseModel):
    run: CodeAuditRunDetail
    findings: list[CodeAuditFindingItem]


def _resolve_window(start_date: str | None, end_date: str | None) -> tuple[datetime, datetime]:
    today = datetime.now(timezone.utc).date()
    try:
        start_day = date.fromisoformat(start_date) if start_date else today - timedelta(days=6)
        end_day = date.fromisoformat(end_date) if end_date else today
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="start_date and end_date must use YYYY-MM-DD") from exc
    if end_day < start_day:
        raise HTTPException(status_code=400, detail="end_date must be on or after start_date")
    start_at = datetime.combine(start_day, time.min, tzinfo=timezone.utc)
    end_at = datetime.combine(end_day + timedelta(days=1), time.min, tzinfo=timezone.utc)
    return start_at, end_at


def _base_where(
    *,
    start_at: datetime,
    end_at: datetime,
    guardrail_name: str | None,
) -> dict[str, object]:
    where: dict[str, object] = {
        "started_at": {
            "gte": start_at,
            "lt": end_at,
        }
    }
    if guardrail_name:
        where["guardrail_name"] = guardrail_name
    return where


def _repository() -> CodeAuditRepository:
    from litellm.proxy.proxy_server import prisma_client

    if prisma_client is None:
        raise HTTPException(status_code=503, detail="Database is not connected")
    return CodeAuditRepository(prisma_client)


@router.get("/code-audit/overview", response_model=CodeAuditOverviewResponse)
async def code_audit_overview(
    start_date: str | None = Query(None),
    end_date: str | None = Query(None),
    guardrail_name: str | None = Query(None),
    user_api_key_dict: UserAPIKeyAuth = Depends(user_api_key_auth),  # noqa: B008
) -> CodeAuditOverviewResponse:
    del user_api_key_dict
    start_at, end_at = _resolve_window(start_date, end_date)
    repository = _repository()
    where = _base_where(start_at=start_at, end_at=end_at, guardrail_name=guardrail_name)
    total = await repository.count_runs(where)
    flagged = await repository.count_runs({**where, "audit_status": "flagged"})
    blocked = await repository.count_runs({**where, "audit_status": "blocked"})
    passed = await repository.count_runs({**where, "audit_status": "passed"})
    return CodeAuditOverviewResponse(
        total_runs=total,
        flagged_runs=flagged,
        blocked_runs=blocked,
        passed_runs=passed,
    )


@router.get("/code-audit/runs", response_model=CodeAuditRunsResponse)
async def code_audit_runs(
    start_date: str | None = Query(None),
    end_date: str | None = Query(None),
    guardrail_name: str | None = Query(None),
    audit_status: str | None = Query(None),
    page: int = Query(1, ge=1),
    page_size: int = Query(100, ge=1, le=100),
    user_api_key_dict: UserAPIKeyAuth = Depends(user_api_key_auth),  # noqa: B008
) -> CodeAuditRunsResponse:
    del user_api_key_dict
    start_at, end_at = _resolve_window(start_date, end_date)
    repository = _repository()
    where = _base_where(start_at=start_at, end_at=end_at, guardrail_name=guardrail_name)
    if audit_status:
        where["audit_status"] = audit_status
    total = await repository.count_runs(where)
    rows = await repository.list_runs(where, skip=(page - 1) * page_size, take=page_size)
    runs = [
        CodeAuditRunItem(
            request_id=row.request_id,
            guardrail_name=row.guardrail_name,
            timestamp=row.started_at,
            action=row.action,
            audit_status=row.audit_status,
            model=row.model,
            user_id=row.user_id,
            user_email=row.user_email,
            team_id=row.team_id,
            key_alias=row.key_alias,
            team_alias=row.team_alias,
            primary_rule_id=row.primary_rule_id,
            primary_severity=row.primary_severity,
            finding_count=row.finding_count,
            latency_ms=row.latency_ms,
        )
        for row in rows
    ]
    return CodeAuditRunsResponse(runs=runs, total=total, page=page, page_size=page_size)


@router.get("/code-audit/runs/{request_id}", response_model=CodeAuditRunDetailResponse)
async def code_audit_run_detail(
    request_id: str,
    guardrail_name: str | None = Query(None),
    user_api_key_dict: UserAPIKeyAuth = Depends(user_api_key_auth),  # noqa: B008
) -> CodeAuditRunDetailResponse:
    del user_api_key_dict
    repository = _repository()
    row = await repository.get_run(request_id=request_id, guardrail_name=guardrail_name)
    if row is None:
        raise HTTPException(status_code=404, detail="Code audit run not found")
    findings = [
        CodeAuditFindingItem(
            finding_id=finding.finding_id,
            request_id=finding.request_id,
            guardrail_name=finding.guardrail_name,
            rule_id=finding.rule_id,
            severity=finding.severity,
            category=finding.category,
            location=finding.location,
            message=finding.message,
            evidence=getattr(finding, "evidence", None),
            created_at=finding.created_at,
        )
        for finding in await repository.list_findings(
            request_id=request_id,
            guardrail_name=row.guardrail_name,
        )
    ]
    return CodeAuditRunDetailResponse(
        run=CodeAuditRunDetail(
            run_id=row.run_id,
            request_id=row.request_id,
            guardrail_id=row.guardrail_id,
            guardrail_name=row.guardrail_name,
            timestamp=row.started_at,
            action=row.action,
            audit_status=row.audit_status,
            model=row.model,
            api_key=row.api_key,
            user_id=row.user_id,
            user_email=row.user_email,
            team_id=row.team_id,
            key_alias=row.key_alias,
            team_alias=row.team_alias,
            primary_rule_id=row.primary_rule_id,
            primary_severity=row.primary_severity,
            finding_count=row.finding_count,
            latency_ms=row.latency_ms,
            input_type=row.input_type,
            stream=row.stream,
            finished_at=row.finished_at,
        ),
        findings=findings,
    )


@router.get("/code-audit/runs/{request_id}/findings", response_model=CodeAuditFindingsResponse)
async def code_audit_findings(
    request_id: str,
    guardrail_name: str | None = Query(None),
    user_api_key_dict: UserAPIKeyAuth = Depends(user_api_key_auth),  # noqa: B008
) -> CodeAuditFindingsResponse:
    del user_api_key_dict
    repository = _repository()
    rows = await repository.list_findings(request_id=request_id, guardrail_name=guardrail_name)
    findings = [
        CodeAuditFindingItem(
            finding_id=row.finding_id,
            request_id=row.request_id,
            guardrail_name=row.guardrail_name,
            rule_id=row.rule_id,
            severity=row.severity,
            category=row.category,
            location=row.location,
            message=row.message,
            evidence=getattr(row, "evidence", None),
            created_at=row.created_at,
        )
        for row in rows
    ]
    return CodeAuditFindingsResponse(findings=findings)
