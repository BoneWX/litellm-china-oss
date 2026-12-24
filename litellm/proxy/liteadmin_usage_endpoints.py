from __future__ import annotations

import asyncio
import calendar
from collections.abc import Awaitable, Callable, Mapping, Sequence
from datetime import date, timedelta
from functools import partial
from itertools import chain
from types import MappingProxyType
from typing import Annotated, Final, Literal, NamedTuple, Protocol

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict

from litellm.proxy._types import CommonProxyErrors, UserAPIKeyAuth
from litellm.proxy.auth.user_api_key_auth import user_api_key_auth
from litellm.proxy.management_endpoints.common_daily_activity import (
    CanonicalDateRange,
    InvalidDateRange,
    ScopeDenied,
    daily_activity_repository,
    get_daily_activity_aggregated,
    parse_canonical_date_range,
    raise_public,
)
from litellm.proxy.management_endpoints.internal_user_endpoints import resolve_user_daily_activity_entity_ids
from litellm.proxy.utils import get_prisma_client_or_throw
from litellm.repositories.daily_activity_repository import DailyActivityRepository
from litellm.types.proxy.management_endpoints.common_daily_activity import (
    DailySpendData,
    SpendAnalyticsPaginatedResponse,
    SpendMetrics,
)
from litellm.types.repositories.daily_activity import DailyActivityScope, DailyActivityTable

router: Final = APIRouter()

MAX_MONTHLY_USAGE_MONTHS: Final = 36
MAX_MONTHLY_USAGE_MODELS: Final = 3
MAX_MONTHLY_USAGE_OVERALL_MODELS: Final = 6
MONTHLY_USAGE_CHUNK_DAYS: Final = 366


class MonthlyUsageModelMetric(BaseModel):
    model_config = ConfigDict(frozen=True)

    model: str
    spend_usd: float
    spend_share_percent: float | None
    spend_change_percent: float | None
    api_requests: int
    request_change_percent: float | None
    total_tokens: int
    token_change_percent: float | None


class MonthlyUsagePoint(BaseModel):
    model_config = ConfigDict(frozen=True)

    month: str
    period_start: date
    period_end: date
    spend_usd: float
    spend_change_usd: float | None
    spend_change_percent: float | None
    api_requests: int
    request_change_percent: float | None
    total_tokens: int
    token_change_percent: float | None
    prompt_tokens: int
    completion_tokens: int
    cache_read_input_tokens: int
    cache_creation_input_tokens: int
    top_models: tuple[MonthlyUsageModelMetric, ...]


class OverallMonthlyModelUsage(BaseModel):
    model_config = ConfigDict(frozen=True)

    model: str
    spend_usd: float
    spend_share_percent: float | None
    api_requests: int
    total_tokens: int
    first_month: str
    last_month: str
    peak_spend_month: str
    latest_month_spend_change_percent: float | None


class MonthlyUsagePeriod(BaseModel):
    model_config = ConfigDict(frozen=True)

    start_date: date
    end_date: date
    month_count: int


class MonthlyUsageComparisonResponse(BaseModel):
    model_config = ConfigDict(frozen=True)

    scope: Literal["gateway", "user"]
    user_id: str | None
    period: MonthlyUsagePeriod
    months: tuple[MonthlyUsagePoint, ...]
    top_models: tuple[OverallMonthlyModelUsage, ...]


class _MetricTotals(NamedTuple):
    spend: float
    api_requests: int
    total_tokens: int
    prompt_tokens: int
    completion_tokens: int
    cache_read_input_tokens: int
    cache_creation_input_tokens: int


class _DailyActivityLoader(Protocol):
    async def __call__(self, scope: DailyActivityScope) -> SpendAnalyticsPaginatedResponse: ...


def _get_monthly_usage_repository() -> DailyActivityRepository:
    return daily_activity_repository(get_prisma_client_or_throw(CommonProxyErrors.db_not_connected_error.value))


def validate_monthly_range(start_date: str, end_date: str) -> CanonicalDateRange:
    parsed: Final = parse_canonical_date_range(start_date, end_date)
    if isinstance(parsed, InvalidDateRange):
        raise_public(parsed)
    month_count: Final = _month_count(parsed.start, parsed.end)
    if month_count > MAX_MONTHLY_USAGE_MONTHS:
        raise_public(
            InvalidDateRange(
                reason=f"Monthly comparison supports at most {MAX_MONTHLY_USAGE_MONTHS} calendar months per call."
            )
        )
    return parsed


def _month_count(start: date, end: date) -> int:
    return (end.year - start.year) * 12 + end.month - start.month + 1


def _month_keys(start: date, end: date) -> tuple[str, ...]:
    return tuple(_month_key(start, offset) for offset in range(_month_count(start, end)))


def _month_key(start: date, offset: int) -> str:
    month_index: Final = start.year * 12 + start.month - 1 + offset
    year, month_zero = divmod(month_index, 12)
    return f"{year:04d}-{month_zero + 1:02d}"


def _month_period(month: str, start: date, end: date) -> tuple[date, date]:
    year, month_number = (int(part) for part in month.split("-"))
    last_day: Final = calendar.monthrange(year, month_number)[1]
    return max(start, date(year, month_number, 1)), min(end, date(year, month_number, last_day))


def _date_chunks(start: date, end: date) -> tuple[CanonicalDateRange, ...]:
    inclusive_days: Final = (end - start).days + 1
    chunk_count: Final = (inclusive_days + MONTHLY_USAGE_CHUNK_DAYS - 1) // MONTHLY_USAGE_CHUNK_DAYS
    return tuple(
        CanonicalDateRange(
            start=start + timedelta(days=index * MONTHLY_USAGE_CHUNK_DAYS),
            end=min(
                end,
                start + timedelta(days=(index + 1) * MONTHLY_USAGE_CHUNK_DAYS - 1),
            ),
        )
        for index in range(chunk_count)
    )


def activity_scopes(
    entity_ids: tuple[str, ...] | None,
    date_range: CanonicalDateRange,
) -> tuple[DailyActivityScope, ...]:
    return tuple(
        DailyActivityScope(
            table=DailyActivityTable.USER,
            entity_id_field="user_id",
            entity_ids=entity_ids,
            exclude_entity_ids=(),
            api_keys=None,
            start_date=chunk.start.isoformat(),
            end_date=chunk.end.isoformat(),
            model=None,
            timezone_offset_minutes=None,
            include_current_utc_day=False,
        )
        for chunk in _date_chunks(date_range.start, date_range.end)
    )


def _metric_totals(metrics: SpendMetrics) -> _MetricTotals:
    return _MetricTotals(
        spend=metrics.spend,
        api_requests=metrics.api_requests,
        total_tokens=metrics.total_tokens,
        prompt_tokens=metrics.prompt_tokens,
        completion_tokens=metrics.completion_tokens,
        cache_read_input_tokens=metrics.cache_read_input_tokens,
        cache_creation_input_tokens=metrics.cache_creation_input_tokens,
    )


def _sum_metric_totals(values: Sequence[_MetricTotals]) -> _MetricTotals:
    return _MetricTotals(
        spend=sum(value.spend for value in values),
        api_requests=sum(value.api_requests for value in values),
        total_tokens=sum(value.total_tokens for value in values),
        prompt_tokens=sum(value.prompt_tokens for value in values),
        completion_tokens=sum(value.completion_tokens for value in values),
        cache_read_input_tokens=sum(value.cache_read_input_tokens for value in values),
        cache_creation_input_tokens=sum(value.cache_creation_input_tokens for value in values),
    )


def _rounded_usd(value: float) -> float:
    return round(value, 6)


def _percent_change(current: float, previous: float | None) -> float | None:
    if previous is None or previous == 0:
        return None
    return round((current - previous) / previous * 100, 2)


def _share_percent(value: float, total: float) -> float | None:
    if total <= 0:
        return None
    return round(value / total * 100, 2)


def _days_for_month(days: Sequence[DailySpendData], month: str) -> tuple[DailySpendData, ...]:
    return tuple(day for day in days if day.date.isoformat().startswith(f"{month}-"))


def _model_totals_for_days(days: Sequence[DailySpendData]) -> Mapping[str, _MetricTotals]:
    names: Final = tuple(sorted(set(chain.from_iterable(tuple(day.breakdown.models) for day in days))))
    return MappingProxyType(
        {
            name: _sum_metric_totals(
                tuple(
                    _metric_totals(day.breakdown.models[name].metrics) for day in days if name in day.breakdown.models
                )
            )
            for name in names
        }
    )


def _top_model_metric(
    name: str,
    current: _MetricTotals,
    previous_model_totals: Mapping[str, _MetricTotals],
    month_total: _MetricTotals,
) -> MonthlyUsageModelMetric:
    previous: Final = previous_model_totals.get(name)
    return MonthlyUsageModelMetric(
        model=name,
        spend_usd=_rounded_usd(current.spend),
        spend_share_percent=_share_percent(current.spend, month_total.spend),
        spend_change_percent=_percent_change(
            current.spend,
            previous.spend if previous is not None else None,
        ),
        api_requests=current.api_requests,
        request_change_percent=_percent_change(
            current.api_requests,
            previous.api_requests if previous is not None else None,
        ),
        total_tokens=current.total_tokens,
        token_change_percent=_percent_change(
            current.total_tokens,
            previous.total_tokens if previous is not None else None,
        ),
    )


def _top_model_metrics(
    model_totals: Mapping[str, _MetricTotals],
    previous_model_totals: Mapping[str, _MetricTotals],
    month_total: _MetricTotals,
) -> tuple[MonthlyUsageModelMetric, ...]:
    ranked: Final = sorted(
        model_totals.items(),
        key=lambda item: (-item[1].spend, -item[1].total_tokens, item[0]),
    )[:MAX_MONTHLY_USAGE_MODELS]
    return tuple(_top_model_metric(name, current, previous_model_totals, month_total) for name, current in ranked)


def _month_point(
    month: str,
    start: date,
    end: date,
    current: _MetricTotals,
    previous: _MetricTotals | None,
    model_totals: Mapping[str, _MetricTotals],
    previous_model_totals: Mapping[str, _MetricTotals],
) -> MonthlyUsagePoint:
    period_start, period_end = _month_period(month, start, end)
    return MonthlyUsagePoint(
        month=month,
        period_start=period_start,
        period_end=period_end,
        spend_usd=_rounded_usd(current.spend),
        spend_change_usd=None if previous is None else _rounded_usd(current.spend - previous.spend),
        spend_change_percent=_percent_change(current.spend, previous.spend if previous is not None else None),
        api_requests=current.api_requests,
        request_change_percent=_percent_change(
            current.api_requests,
            previous.api_requests if previous is not None else None,
        ),
        total_tokens=current.total_tokens,
        token_change_percent=_percent_change(
            current.total_tokens,
            previous.total_tokens if previous is not None else None,
        ),
        prompt_tokens=current.prompt_tokens,
        completion_tokens=current.completion_tokens,
        cache_read_input_tokens=current.cache_read_input_tokens,
        cache_creation_input_tokens=current.cache_creation_input_tokens,
        top_models=_top_model_metrics(model_totals, previous_model_totals, current),
    )


def _model_names(monthly_models: Mapping[str, Mapping[str, _MetricTotals]]) -> tuple[str, ...]:
    return tuple(sorted(set(chain.from_iterable(monthly_models.values()))))


def _aggregate_model(
    name: str,
    months: Sequence[str],
    monthly_models: Mapping[str, Mapping[str, _MetricTotals]],
) -> _MetricTotals:
    return _sum_metric_totals(tuple(monthly_models[month][name] for month in months if name in monthly_models[month]))


def _overall_model_usage(
    name: str,
    months: Sequence[str],
    monthly_models: Mapping[str, Mapping[str, _MetricTotals]],
    overall_spend: float,
) -> OverallMonthlyModelUsage:
    total: Final = _aggregate_model(name, months, monthly_models)
    active_months: Final = tuple(
        month
        for month in months
        if name in monthly_models[month]
        and (
            monthly_models[month][name].spend > 0
            or monthly_models[month][name].api_requests > 0
            or monthly_models[month][name].total_tokens > 0
        )
    )
    observed_months: Final = active_months or tuple(month for month in months if name in monthly_models[month])
    first_month: Final = observed_months[0]
    last_month: Final = observed_months[-1]
    peak_month: Final = max(
        observed_months,
        key=lambda month: monthly_models[month][name].spend,
    )
    last_index: Final = months.index(last_month)
    previous_month: Final = months[last_index - 1] if last_index > 0 else None
    latest: Final = monthly_models[last_month][name]
    previous: Final = monthly_models.get(previous_month, {}).get(name) if previous_month is not None else None
    return OverallMonthlyModelUsage(
        model=name,
        spend_usd=_rounded_usd(total.spend),
        spend_share_percent=_share_percent(total.spend, overall_spend),
        api_requests=total.api_requests,
        total_tokens=total.total_tokens,
        first_month=first_month,
        last_month=last_month,
        peak_spend_month=peak_month,
        latest_month_spend_change_percent=_percent_change(
            latest.spend,
            previous.spend if previous is not None else None,
        ),
    )


def build_monthly_usage_response(
    days: Sequence[DailySpendData],
    entity_ids: tuple[str, ...] | None,
    date_range: CanonicalDateRange,
) -> MonthlyUsageComparisonResponse:
    months: Final = _month_keys(date_range.start, date_range.end)
    monthly_totals: Final = MappingProxyType(
        {
            month: _sum_metric_totals(tuple(_metric_totals(day.metrics) for day in _days_for_month(days, month)))
            for month in months
        }
    )
    monthly_models: Final = MappingProxyType(
        {month: _model_totals_for_days(_days_for_month(days, month)) for month in months}
    )
    points: Final = tuple(
        _month_point(
            month,
            date_range.start,
            date_range.end,
            monthly_totals[month],
            monthly_totals[months[index - 1]] if index > 0 else None,
            monthly_models[month],
            monthly_models[months[index - 1]] if index > 0 else MappingProxyType({}),
        )
        for index, month in enumerate(months)
    )
    overall_spend: Final = sum(monthly_totals[month].spend for month in months)
    all_models: Final = _model_names(monthly_models)
    ranked_models: Final = tuple(
        sorted(
            all_models,
            key=lambda name: (
                -_aggregate_model(name, months, monthly_models).spend,
                -_aggregate_model(name, months, monthly_models).total_tokens,
                name,
            ),
        )[:MAX_MONTHLY_USAGE_OVERALL_MODELS]
    )
    return MonthlyUsageComparisonResponse(
        scope="gateway" if entity_ids is None else "user",
        user_id=entity_ids[0] if entity_ids is not None and len(entity_ids) == 1 else None,
        period=MonthlyUsagePeriod(
            start_date=date_range.start,
            end_date=date_range.end,
            month_count=len(months),
        ),
        months=points,
        top_models=tuple(_overall_model_usage(name, months, monthly_models, overall_spend) for name in ranked_models),
    )


async def _fetch_activity_chunk(
    repository: DailyActivityRepository,
    scope: DailyActivityScope,
) -> SpendAnalyticsPaginatedResponse:
    return await get_daily_activity_aggregated(
        repository,
        scope,
        include_entity_breakdown=False,
        include_guardrail_breakdown=False,
        api_key_limit=1,
    )


async def load_monthly_usage_comparison(
    loader: _DailyActivityLoader,
    entity_ids: tuple[str, ...] | None,
    date_range: CanonicalDateRange,
) -> MonthlyUsageComparisonResponse:
    scopes: Final = activity_scopes(entity_ids, date_range)
    responses: Final = await asyncio.gather(*(loader(scope) for scope in scopes))
    days: Final = tuple(chain.from_iterable(tuple(response.results) for response in responses))
    return build_monthly_usage_response(days, entity_ids, date_range)


@router.get(
    "/aria/usage/monthly-comparison",
    dependencies=[Depends(user_api_key_auth)],
    include_in_schema=False,
)
async def monthly_usage_comparison(
    start_date: Annotated[str, Query(description="Start date in YYYY-MM-DD format")],
    end_date: Annotated[str, Query(description="End date in YYYY-MM-DD format")],
    user_api_key_dict: Annotated[UserAPIKeyAuth, Depends(user_api_key_auth)],
    repository: Annotated[DailyActivityRepository, Depends(_get_monthly_usage_repository)],
    user_id: Annotated[str | None, Query(description="Optional user filter for admin usage views")] = None,
) -> MonthlyUsageComparisonResponse:
    date_range: Final = validate_monthly_range(start_date, end_date)
    entity_ids: Final = resolve_user_daily_activity_entity_ids(
        user_id=user_id,
        user_api_key_dict=user_api_key_dict,
    )
    if isinstance(entity_ids, ScopeDenied):
        raise_public(entity_ids)
    loader: Final[Callable[[DailyActivityScope], Awaitable[SpendAnalyticsPaginatedResponse]]] = partial(
        _fetch_activity_chunk,
        repository,
    )
    return await load_monthly_usage_comparison(loader, entity_ids, date_range)
