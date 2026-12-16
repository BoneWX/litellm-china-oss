from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import Final

from typing_extensions import TypedDict

from litellm.repositories.table_repositories import PrismaTableRepository


class CodeAuditRunRecord(TypedDict, total=False):
    request_id: str
    guardrail_id: str | None
    guardrail_name: str
    model: str | None
    api_key: str | None
    user_id: str | None
    user_email: str | None
    team_id: str | None
    key_alias: str | None
    team_alias: str | None
    action: str
    audit_status: str
    input_type: str
    finding_count: int
    primary_rule_id: str | None
    primary_severity: str | None
    latency_ms: float | None
    stream: bool | None
    started_at: datetime
    finished_at: datetime | None


class CodeAuditFindingRecord(TypedDict):
    rule_id: str
    severity: str
    category: str
    location: str
    message: str | None
    evidence: dict[str, object] | None


class CodeAuditRunRepository(PrismaTableRepository["prisma_models.LiteLLM_CodeAuditRun"]):
    table_name = "litellm_codeauditrun"


class CodeAuditFindingRepository(PrismaTableRepository["prisma_models.LiteLLM_CodeAuditFinding"]):
    table_name = "litellm_codeauditfinding"


class CodeAuditRepository:
    def __init__(self, prisma_client: object) -> None:
        self.runs: Final = CodeAuditRunRepository(prisma_client)
        self.findings: Final = CodeAuditFindingRepository(prisma_client)

    async def store_result(
        self,
        run: CodeAuditRunRecord,
        findings: Sequence[CodeAuditFindingRecord],
    ) -> object:
        request_id = run["request_id"]
        guardrail_name = run["guardrail_name"]
        stored_run = await self.runs.table.upsert(
            where={
                "request_id_guardrail_name": {
                    "request_id": request_id,
                    "guardrail_name": guardrail_name,
                }
            },
            data={"create": dict(run), "update": dict(run)},
        )
        for finding in findings:
            record = {
                **finding,
                "run_id": stored_run.run_id,
                "request_id": request_id,
                "guardrail_name": guardrail_name,
            }
            await self.findings.table.upsert(
                where={
                    "run_id_rule_id_location": {
                        "run_id": stored_run.run_id,
                        "rule_id": finding["rule_id"],
                        "location": finding["location"],
                    }
                },
                data={"create": record, "update": record},
            )
        return stored_run

    async def count_runs(self, where: Mapping[str, object]) -> int:
        return await self.runs.table.count(where=dict(where))

    async def list_runs(
        self,
        where: Mapping[str, object],
        *,
        skip: int,
        take: int,
    ) -> list[object]:
        return await self.runs.table.find_many(
            where=dict(where),
            order={"started_at": "desc"},
            skip=skip,
            take=take,
        )

    async def get_run(
        self,
        *,
        request_id: str,
        guardrail_name: str | None = None,
    ) -> object | None:
        if guardrail_name:
            return await self.runs.table.find_unique(
                where={
                    "request_id_guardrail_name": {
                        "request_id": request_id,
                        "guardrail_name": guardrail_name,
                    }
                }
            )
        rows = await self.runs.table.find_many(
            where={"request_id": request_id},
            order={"started_at": "desc"},
            take=1,
        )
        return rows[0] if rows else None

    async def list_findings(
        self,
        *,
        request_id: str,
        guardrail_name: str | None = None,
    ) -> list[object]:
        where: dict[str, object] = {"request_id": request_id}
        if guardrail_name:
            where["guardrail_name"] = guardrail_name
        return await self.findings.table.find_many(
            where=where,
            order={"severity": "asc"},
        )
