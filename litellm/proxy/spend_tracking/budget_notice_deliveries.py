import json
from collections.abc import Mapping, Sequence
from typing import Final, Protocol, cast


class BudgetNoticeDeliveryStore(Protocol):
    async def claim(
        self,
        *,
        key_hash: str,
        period_key: str,
        thresholds: tuple[str, ...],
    ) -> frozenset[str]: ...

    async def clear(self, *, key_hash: str, period_key: str) -> None: ...


class _QueryDatabase(Protocol):
    async def query_raw(self, query: str, *args: object) -> object: ...

    async def execute_raw(self, query: str, *args: object) -> object: ...


_CLAIM_DELIVERIES_SQL: Final = """
INSERT INTO "LiteLLM_BudgetNoticeDelivery" (key_hash, period_key, threshold)
SELECT $1, $2, pending.threshold
FROM jsonb_array_elements_text($3::jsonb) AS pending(threshold)
ON CONFLICT (key_hash, period_key, threshold) DO NOTHING
RETURNING threshold
"""

_CLEAR_DELIVERIES_SQL: Final = """
DELETE FROM "LiteLLM_BudgetNoticeDelivery"
WHERE key_hash = $1 AND period_key = $2
"""

_PRUNE_OLDER_PERIODS_SQL: Final = """
DELETE FROM "LiteLLM_BudgetNoticeDelivery"
WHERE key_hash = $1 AND period_key LIKE $2 AND period_key < $3
"""

_CLEANUP_DELIVERIES_SQL: Final = """
DELETE FROM "LiteLLM_BudgetNoticeDelivery"
WHERE delivered_at < ((CURRENT_TIMESTAMP AT TIME ZONE 'UTC') - ($1 * INTERVAL '1 day'))
  AND period_key LIKE 'monthly:%'
"""

BUDGET_NOTICE_DELIVERY_RETENTION_DAYS: Final = 400


def _claimed_threshold(row: object) -> str | None:
    if isinstance(row, Mapping):
        value = cast(Mapping[str, object], row).get("threshold")
        return value if isinstance(value, str) else None
    value = getattr(row, "threshold", None)
    return value if isinstance(value, str) else None


class PrismaBudgetNoticeDeliveryStore:
    def __init__(self, prisma_client: object) -> None:
        database: object = getattr(prisma_client, "db", None)
        if database is None:
            raise TypeError("budget notice delivery storage requires a Prisma database client")
        self._database: Final = cast(_QueryDatabase, database)

    async def claim(
        self,
        *,
        key_hash: str,
        period_key: str,
        thresholds: tuple[str, ...],
    ) -> frozenset[str]:
        if not thresholds:
            return frozenset()
        period_prefix = period_key.split(":", 1)[0]
        if period_prefix in {"monthly", "budget"}:
            await self._database.execute_raw(
                _PRUNE_OLDER_PERIODS_SQL,
                key_hash,
                f"{period_prefix}:%",
                period_key,
            )
        rows: Final = cast(
            Sequence[object],
            await self._database.query_raw(
                _CLAIM_DELIVERIES_SQL,
                key_hash,
                period_key,
                json.dumps(list(thresholds)),
            ),
        )
        return frozenset(threshold for row in rows if (threshold := _claimed_threshold(row)) is not None)

    async def clear(self, *, key_hash: str, period_key: str) -> None:
        await self._database.execute_raw(_CLEAR_DELIVERIES_SQL, key_hash, period_key)


async def cleanup_expired_budget_notice_deliveries(
    prisma_client: object,
    *,
    retention_days: int = BUDGET_NOTICE_DELIVERY_RETENTION_DAYS,
) -> None:
    """Prune old monthly delivery records.

    Lifetime and custom budget-cycle records stay until their own cycle advances.
    """
    database: object = getattr(prisma_client, "db", None)
    if database is None:
        return
    await cast(_QueryDatabase, database).execute_raw(_CLEANUP_DELIVERIES_SQL, retention_days)
