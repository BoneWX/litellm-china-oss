from __future__ import annotations

import json
from collections.abc import Mapping
from datetime import date as Date
from typing import Final

import pytest
from fastapi import HTTPException

from litellm.proxy import liteadmin_usage_endpoints as endpoints
from litellm.proxy.auth.route_checks import RouteChecks
from litellm.proxy.management_endpoints.common_daily_activity import CanonicalDateRange
from litellm.types.proxy.management_endpoints.common_daily_activity import (
    BreakdownMetrics,
    DailySpendData,
    MetricWithMetadata,
    SpendAnalyticsPaginatedResponse,
    SpendMetrics,
)
from litellm.types.repositories.daily_activity import DailyActivityScope


def _metrics(
    *,
    spend: float = 0.0,
    requests: int = 0,
    prompt_tokens: int = 0,
    completion_tokens: int = 0,
    cache_read_tokens: int = 0,
    cache_creation_tokens: int = 0,
) -> SpendMetrics:
    return SpendMetrics(
        spend=spend,
        api_requests=requests,
        total_tokens=prompt_tokens + completion_tokens,
        prompt_tokens=prompt_tokens,
        completion_tokens=completion_tokens,
        cache_read_input_tokens=cache_read_tokens,
        cache_creation_input_tokens=cache_creation_tokens,
    )


def _day(
    value: str,
    total: SpendMetrics,
    models: Mapping[str, SpendMetrics],
) -> DailySpendData:
    return DailySpendData(
        date=Date.fromisoformat(value),
        metrics=total,
        breakdown=BreakdownMetrics(
            models={name: MetricWithMetadata(metrics=metric) for name, metric in models.items()}
        ),
    )


class _ChunkLoader:
    def __init__(self) -> None:
        self.scopes: tuple[DailyActivityScope, ...] = ()

    async def __call__(self, scope: DailyActivityScope) -> SpendAnalyticsPaginatedResponse:
        self.scopes = (*self.scopes, scope)
        return SpendAnalyticsPaginatedResponse(
            results=[
                _day(
                    scope.start_date,
                    _metrics(spend=1.0, requests=1, prompt_tokens=10, completion_tokens=5),
                    {
                        "chat-model": _metrics(
                            spend=1.0,
                            requests=1,
                            prompt_tokens=10,
                            completion_tokens=5,
                        )
                    },
                )
            ]
        )


def _full_month(index: int) -> DailySpendData:
    year: Final = 2024 + index // 12
    month: Final = index % 12 + 1
    total: Final = _metrics(
        spend=120.0 + index,
        requests=100 + index,
        prompt_tokens=10_000 + index * 100,
        completion_tokens=2_000 + index * 20,
        cache_read_tokens=3_000 + index * 30,
        cache_creation_tokens=500 + index * 5,
    )
    return _day(
        f"{year:04d}-{month:02d}-15",
        total,
        {
            f"provider/long-model-name-{model}-{index}": _metrics(
                spend=40.0 + model,
                requests=30 + model,
                prompt_tokens=3_000 + model * 100,
                completion_tokens=600 + model * 20,
                cache_read_tokens=1_000 + model * 10,
            )
            for model in range(3)
        },
    )


def test_monthly_comparison_aggregates_months_changes_and_top_models() -> None:
    days: Final = (
        _day(
            "2026-01-10",
            _metrics(
                spend=10.0,
                requests=10,
                prompt_tokens=80,
                completion_tokens=20,
                cache_read_tokens=40,
                cache_creation_tokens=30,
            ),
            {
                "alpha": _metrics(
                    spend=8.0,
                    requests=8,
                    prompt_tokens=60,
                    completion_tokens=20,
                    cache_read_tokens=30,
                ),
                "beta": _metrics(
                    spend=2.0,
                    requests=2,
                    prompt_tokens=20,
                    completion_tokens=0,
                    cache_read_tokens=10,
                ),
            },
        ),
        _day(
            "2026-01-20",
            _metrics(
                spend=5.0,
                requests=5,
                prompt_tokens=35,
                completion_tokens=15,
                cache_read_tokens=10,
                cache_creation_tokens=10,
            ),
            {
                "alpha": _metrics(
                    spend=5.0,
                    requests=5,
                    prompt_tokens=35,
                    completion_tokens=15,
                    cache_read_tokens=10,
                )
            },
        ),
        _day(
            "2026-02-12",
            _metrics(spend=24.0, requests=12, prompt_tokens=200, completion_tokens=40, cache_read_tokens=80),
            {
                "alpha": _metrics(
                    spend=12.0,
                    requests=6,
                    prompt_tokens=100,
                    completion_tokens=20,
                    cache_read_tokens=40,
                ),
                "gamma": _metrics(
                    spend=12.0,
                    requests=6,
                    prompt_tokens=100,
                    completion_tokens=20,
                    cache_read_tokens=40,
                ),
            },
        ),
    )

    response: Final = endpoints.build_monthly_usage_response(
        days,
        ("user-1",),
        CanonicalDateRange(start=Date(2026, 1, 1), end=Date(2026, 3, 15)),
    )

    assert response.scope == "user"
    assert response.user_id == "user-1"
    assert response.period.month_count == 3
    assert [month.month for month in response.months] == ["2026-01", "2026-02", "2026-03"]

    january, february, march = response.months
    assert january.period_start == Date(2026, 1, 1)
    assert january.period_end == Date(2026, 1, 31)
    assert january.spend_usd == 15.0
    assert january.spend_change_usd is None
    assert january.spend_change_percent is None
    assert january.api_requests == 15
    assert january.total_tokens == 150
    assert january.cache_read_input_tokens == 50
    assert january.cache_creation_input_tokens == 40
    assert [model.model for model in january.top_models] == ["alpha", "beta"]
    assert january.top_models[0].spend_usd == 13.0
    assert january.top_models[0].spend_share_percent == 86.67

    assert february.spend_usd == 24.0
    assert february.spend_change_usd == 9.0
    assert february.spend_change_percent == 60.0
    assert february.request_change_percent == -20.0
    assert february.token_change_percent == 60.0
    alpha_february: Final = next(model for model in february.top_models if model.model == "alpha")
    assert alpha_february.spend_change_percent == -7.69
    assert alpha_february.request_change_percent == -53.85
    assert alpha_february.token_change_percent == -7.69

    assert march.spend_usd == 0.0
    assert march.spend_change_usd == -24.0
    assert march.spend_change_percent == -100.0
    assert march.top_models == ()

    assert [model.model for model in response.top_models] == ["alpha", "gamma", "beta"]
    alpha_total: Final = response.top_models[0]
    assert alpha_total.spend_usd == 25.0
    assert alpha_total.peak_spend_month == "2026-01"
    assert alpha_total.first_month == "2026-01"
    assert alpha_total.last_month == "2026-02"
    assert alpha_total.latest_month_spend_change_percent == -7.69


def test_monthly_comparison_enforces_calendar_month_limit() -> None:
    allowed: Final = endpoints.validate_monthly_range("2024-01-01", "2026-12-31")
    assert allowed.start == Date(2024, 1, 1)
    assert allowed.end == Date(2026, 12, 31)

    with pytest.raises(HTTPException) as too_wide:
        endpoints.validate_monthly_range("2024-01-01", "2027-01-01")
    assert too_wide.value.status_code == 400

    with pytest.raises(HTTPException) as reversed_range:
        endpoints.validate_monthly_range("2026-02-01", "2026-01-01")
    assert reversed_range.value.status_code == 400


def test_monthly_comparison_response_stays_compact_for_36_active_months() -> None:
    response: Final = endpoints.build_monthly_usage_response(
        tuple(_full_month(index) for index in range(36)),
        None,
        CanonicalDateRange(start=Date(2024, 1, 1), end=Date(2026, 12, 31)),
    )

    encoded: Final = json.dumps(
        response.model_dump(mode="json"),
        separators=(",", ":"),
    )

    assert len(response.months) == 36
    assert all(len(month.top_models) == 3 for month in response.months)
    assert len(encoded) < 40_000


@pytest.mark.asyncio
async def test_monthly_comparison_chunks_and_merges_three_year_history() -> None:
    date_range: Final = CanonicalDateRange(start=Date(2024, 1, 1), end=Date(2026, 12, 31))
    scopes: Final = endpoints.activity_scopes(("user-1",), date_range)

    assert len(scopes) == 3
    assert scopes[0].start_date == "2024-01-01"
    assert scopes[0].end_date == "2024-12-31"
    assert scopes[1].start_date == "2025-01-01"
    assert scopes[2].end_date == "2026-12-31"
    assert all(scope.entity_ids == ("user-1",) for scope in scopes)

    loader: Final = _ChunkLoader()
    response: Final = await endpoints.load_monthly_usage_comparison(
        loader,
        ("user-1",),
        date_range,
    )

    assert [scope.start_date for scope in loader.scopes] == ["2024-01-01", "2025-01-01", "2026-01-02"]
    assert response.period.month_count == 36
    active_months: Final = tuple(month for month in response.months if month.spend_usd > 0)
    assert [month.month for month in active_months] == ["2024-01", "2025-01", "2026-01"]
    assert sum(month.spend_usd for month in response.months) == 3.0
    assert response.top_models[0].spend_usd == 3.0


def test_monthly_usage_route_is_available_to_non_admin_sessions() -> None:
    assert RouteChecks.is_info_route("/aria/usage/monthly-comparison") is True
