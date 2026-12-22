from types import SimpleNamespace
from typing import Final

import pytest

from litellm.proxy.spend_tracking.budget_notice_deliveries import (
    PrismaBudgetNoticeDeliveryStore,
    cleanup_expired_budget_notice_deliveries,
)


class _Database:
    def __init__(self) -> None:
        self.query_calls: list[tuple[str, tuple[object, ...]]] = []
        self.execute_calls: list[tuple[str, tuple[object, ...]]] = []

    async def query_raw(self, query: str, *args: object) -> object:
        self.query_calls.append((query, args))
        return [{"threshold": "100"}, SimpleNamespace(threshold="300")]

    async def execute_raw(self, query: str, *args: object) -> object:
        self.execute_calls.append((query, args))
        return None


@pytest.mark.asyncio
async def test_delivery_store_returns_only_rows_atomically_inserted_for_this_claim() -> None:
    database = _Database()
    store: Final = PrismaBudgetNoticeDeliveryStore(SimpleNamespace(db=database))

    claimed = await store.claim(
        key_hash="key-hash",
        period_key="monthly:2026-12-01T00:00:00Z",
        thresholds=("100", "300"),
    )

    assert claimed == frozenset({"100", "300"})
    prune_query, prune_args = database.execute_calls[0]
    assert 'DELETE FROM "LiteLLM_BudgetNoticeDelivery"' in prune_query
    assert prune_args == ("key-hash", "monthly:%", "monthly:2026-12-01T00:00:00Z")
    query, args = database.query_calls[0]
    assert "ON CONFLICT (key_hash, period_key, threshold) DO NOTHING" in query
    assert args == ("key-hash", "monthly:2026-12-01T00:00:00Z", '["100", "300"]')


@pytest.mark.asyncio
async def test_delivery_store_can_clear_a_rearmed_lifetime_period() -> None:
    database = _Database()
    store: Final = PrismaBudgetNoticeDeliveryStore(SimpleNamespace(db=database))

    await store.clear(key_hash="key-hash", period_key="lifetime")

    query, args = database.execute_calls[0]
    assert 'DELETE FROM "LiteLLM_BudgetNoticeDelivery"' in query
    assert args == ("key-hash", "lifetime")


@pytest.mark.asyncio
async def test_cleanup_prunes_old_period_rows_but_preserves_lifetime_rows() -> None:
    database = _Database()

    await cleanup_expired_budget_notice_deliveries(SimpleNamespace(db=database), retention_days=400)

    query, args = database.execute_calls[0]
    assert "period_key LIKE 'monthly:%'" in query
    assert "period_key LIKE 'budget:%'" not in query
    assert "period_key = 'lifetime'" not in query
    assert args == (400,)
