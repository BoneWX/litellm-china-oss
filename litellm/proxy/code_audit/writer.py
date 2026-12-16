from collections.abc import Mapping
from datetime import datetime, timezone
from typing import Final

from litellm._logging import verbose_proxy_logger
from litellm.integrations.custom_logger import CustomLogger
from litellm.repositories.code_audit_repository import (
    CodeAuditFindingRecord,
    CodeAuditRepository,
    CodeAuditRunRecord,
)

_STATUS_ACTION: Final[dict[str, str]] = {
    "success": "allow",
    "guardrail_flagged": "flag",
    "guardrail_intervened": "block",
}

_STATUS_LABEL: Final[dict[str, str]] = {
    "success": "passed",
    "guardrail_flagged": "flagged",
    "guardrail_intervened": "blocked",
    "guardrail_failed_to_respond": "failed",
    "not_run": "not_run",
}

_SEVERITY_ORDER: Final[dict[str, int]] = {
    "high": 3,
    "medium": 2,
    "low": 1,
}


class CodeAuditWriter(CustomLogger):
    def __init__(self, repository: CodeAuditRepository) -> None:
        self.repository = repository

    @staticmethod
    def _timestamp(value: object, fallback: datetime) -> datetime:
        if isinstance(value, datetime):
            return value
        if isinstance(value, (int, float)):
            return datetime.fromtimestamp(value, tz=timezone.utc)
        return fallback

    @staticmethod
    def _finding_records(response: Mapping[str, object]) -> list[CodeAuditFindingRecord]:
        raw_findings = response.get("findings")
        if not isinstance(raw_findings, list):
            return []
        records: Final[list[CodeAuditFindingRecord]] = []
        seen: Final[set[tuple[str, str]]] = set()
        for raw in raw_findings:
            if not isinstance(raw, Mapping):
                continue
            rule_id = raw.get("rule_id")
            if not isinstance(rule_id, str) or not rule_id:
                continue
            location = raw.get("location")
            normalized_location = location if isinstance(location, str) else ""
            key = (rule_id, normalized_location)
            if key in seen:
                continue
            seen.add(key)
            severity = raw.get("severity")
            category = raw.get("category")
            message = raw.get("message")
            evidence = raw.get("evidence")
            records.append(
                {
                    "rule_id": rule_id,
                    "severity": severity if isinstance(severity, str) else "unknown",
                    "category": category if isinstance(category, str) else "unknown",
                    "location": normalized_location,
                    "message": message if isinstance(message, str) else None,
                    "evidence": dict(evidence) if isinstance(evidence, Mapping) else None,
                }
            )
        return records

    @staticmethod
    def _metadata_string(metadata: Mapping[str, object], key: str) -> str | None:
        value = metadata.get(key)
        return value if isinstance(value, str) and value else None

    @classmethod
    def extract_results(
        cls,
        payload: Mapping[str, object],
        *,
        fallback_finished_at: datetime,
    ) -> list[tuple[CodeAuditRunRecord, list[CodeAuditFindingRecord]]]:
        guardrail_information = payload.get("guardrail_information")
        if not isinstance(guardrail_information, list):
            return []
        metadata = payload.get("metadata")
        safe_metadata: Final[Mapping[str, object]] = metadata if isinstance(metadata, Mapping) else {}
        request_id = payload.get("id")
        if not isinstance(request_id, str) or not request_id:
            return []
        results: Final[list[tuple[CodeAuditRunRecord, list[CodeAuditFindingRecord]]]] = []
        for entry in guardrail_information:
            if not isinstance(entry, Mapping) or entry.get("guardrail_provider") != "code_audit":
                continue
            guardrail_name = entry.get("guardrail_name")
            if not isinstance(guardrail_name, str) or not guardrail_name:
                continue
            response = entry.get("guardrail_response")
            response_map: Final[Mapping[str, object]] = response if isinstance(response, Mapping) else {}
            findings = cls._finding_records(response_map)
            status = entry.get("guardrail_status")
            normalized_status = status if isinstance(status, str) else "guardrail_failed_to_respond"
            action = _STATUS_ACTION.get(normalized_status, "allow")
            response_action = response_map.get("action")
            if isinstance(response_action, str) and response_action in {"allow", "flag", "block"}:
                action = response_action
            primary = max(
                findings,
                key=lambda finding: _SEVERITY_ORDER.get(finding["severity"], 0),
                default=None,
            )
            input_type = response_map.get("input_type")
            latency = entry.get("duration")
            guardrail_id = entry.get("guardrail_id")
            run: CodeAuditRunRecord = {
                "request_id": request_id,
                "guardrail_id": guardrail_id if isinstance(guardrail_id, str) else None,
                "guardrail_name": guardrail_name,
                "model": payload.get("model") if isinstance(payload.get("model"), str) else None,
                "api_key": safe_metadata.get("user_api_key_hash")
                if isinstance(safe_metadata.get("user_api_key_hash"), str)
                else None,
                "user_id": cls._metadata_string(safe_metadata, "user_api_key_user_id"),
                "user_email": cls._metadata_string(safe_metadata, "user_api_key_user_email"),
                "team_id": cls._metadata_string(safe_metadata, "user_api_key_team_id"),
                "key_alias": cls._metadata_string(safe_metadata, "user_api_key_alias"),
                "team_alias": cls._metadata_string(safe_metadata, "user_api_key_team_alias"),
                "action": action,
                "audit_status": _STATUS_LABEL.get(normalized_status, "failed"),
                "input_type": input_type if isinstance(input_type, str) else "request",
                "finding_count": len(findings),
                "primary_rule_id": primary["rule_id"] if primary else None,
                "primary_severity": primary["severity"] if primary else None,
                "latency_ms": round(float(latency) * 1000, 3) if isinstance(latency, (int, float)) else None,
                "stream": payload.get("stream") if isinstance(payload.get("stream"), bool) else None,
                "started_at": cls._timestamp(payload.get("startTime"), fallback_finished_at),
                "finished_at": cls._timestamp(payload.get("endTime"), fallback_finished_at),
            }
            results.append((run, findings))
        return results

    async def _persist(
        self,
        kwargs: Mapping[str, object],
        *,
        finished_at: datetime,
    ) -> None:
        payload = kwargs.get("standard_logging_object")
        if not isinstance(payload, Mapping):
            return
        results = self.extract_results(payload, fallback_finished_at=finished_at)
        for run, findings in results:
            try:
                await self.repository.store_result(run, findings)
            except Exception as exc:  # noqa: BLE001  # persistence must never fail the model request
                verbose_proxy_logger.warning(
                    "Code audit persistence failed for request_id=%s guardrail=%s: %s",
                    run["request_id"],
                    run["guardrail_name"],
                    exc,
                )

    async def async_log_success_event(self, kwargs, response_obj, start_time, end_time):
        await self._persist(kwargs, finished_at=end_time)

    async def async_log_failure_event(self, kwargs, response_obj, start_time, end_time):
        await self._persist(kwargs, finished_at=end_time)
