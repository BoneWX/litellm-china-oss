from datetime import datetime, time, timezone
from typing import Final
from unittest.mock import AsyncMock

import pytest

from litellm.proxy import proxy_server
from litellm.proxy.common_utils.timezone_utils import BudgetResetSettings
from litellm.proxy.spend_tracking.budget_notice_windows import (
    budget_notice_counter_key,
    resolve_budget_notice_window,
)


def test_monthly_notice_window_uses_configured_timezone_and_calendar_month_boundary() -> None:
    settings: Final = BudgetResetSettings(timezone="Asia/Shanghai", reset_time_of_day=time(0, 0))
    now: Final = datetime(2026, 12, 15, 8, 0, tzinfo=timezone.utc)

    window = resolve_budget_notice_window("monthly", now=now, settings=settings)

    assert window is not None
    assert window.window_start == datetime(2026, 11, 30, 16, 0, tzinfo=timezone.utc)
    assert window.next_reset_at == datetime(2026, 12, 31, 16, 0, tzinfo=timezone.utc)
    assert window.period_key == "2026-11-30T16:00:00Z"
    assert budget_notice_counter_key("key-hash", window) == ("spend:key_notice:key-hash:monthly:2026-11-30T16:00:00Z")


def test_monthly_notice_window_rolls_at_the_local_first_of_the_month() -> None:
    settings: Final = BudgetResetSettings(timezone="Asia/Shanghai", reset_time_of_day=time(0, 0))
    now: Final = datetime(2026, 12, 31, 16, 0, 1, tzinfo=timezone.utc)

    window = resolve_budget_notice_window("monthly", now=now, settings=settings)

    assert window is not None
    assert window.window_start == datetime(2026, 12, 31, 16, 0, tzinfo=timezone.utc)
    assert window.next_reset_at == datetime(2027, 1, 31, 16, 0, tzinfo=timezone.utc)


def test_lifetime_notice_has_no_monthly_window() -> None:
    assert resolve_budget_notice_window(None) is None


@pytest.mark.asyncio
async def test_completed_cost_updates_the_persisted_monthly_notice_window(monkeypatch: pytest.MonkeyPatch) -> None:
    prepare = AsyncMock(return_value="pending-counter")
    enqueue = AsyncMock()
    apply = AsyncMock()
    monkeypatch.setattr(proxy_server, "_prepare_window_spend_counter_increment", prepare)
    monkeypatch.setattr(proxy_server, "_enqueue_window_spend_row_update", enqueue)
    monkeypatch.setattr(proxy_server, "_apply_spend_counter_increments", apply)
    started_at: Final = datetime(2026, 12, 15, 8, 0, tzinfo=timezone.utc)

    await proxy_server._increment_budget_notice_window(  # pyright: ignore[reportPrivateUsage]  # direct unit coverage of the isolated cost callback branch
        token="hashed-key",
        response_cost=2.75,
        request_started_at=started_at,
        period="monthly",
    )

    prepare.assert_awaited_once()
    assert prepare.await_args is not None
    assert enqueue.await_args is not None
    prepare_kwargs = prepare.await_args.kwargs
    assert prepare_kwargs["entity_type"] == "Key"
    assert prepare_kwargs["entity_id"] == "hashed-key"
    assert prepare_kwargs["window_duration"] == "notice:monthly"
    assert prepare_kwargs["increment"] == 2.75
    enqueue.assert_awaited_once()
    assert enqueue.await_args.kwargs["window_duration"] == "notice:monthly"
    assert enqueue.await_args.kwargs["increment"] == 2.75
    apply.assert_awaited_once_with(pending=("pending-counter",))


@pytest.mark.asyncio
async def test_notice_window_failure_does_not_fail_the_main_spend_callback(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        proxy_server,
        "_prepare_window_spend_counter_increment",
        AsyncMock(side_effect=RuntimeError("notice window unavailable")),
    )

    await proxy_server._increment_budget_notice_window(  # pyright: ignore[reportPrivateUsage]  # direct unit coverage of the isolated cost callback branch
        token="hashed-key",
        response_cost=1.0,
        request_started_at=datetime(2026, 12, 15, tzinfo=timezone.utc),
        period="monthly",
    )
