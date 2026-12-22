from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Final

from litellm.litellm_core_utils.duration_parser import get_budget_window_start, get_next_standardized_reset_time
from litellm.proxy.common_utils.timezone_utils import BudgetResetSettings, get_budget_reset_settings
from litellm.types.proxy.budget_notice import BudgetNoticePeriod

MONTHLY_NOTICE_DURATION: Final = "30d"


@dataclass(frozen=True, slots=True)
class BudgetNoticeWindow:
    period: BudgetNoticePeriod
    window_start: datetime
    next_reset_at: datetime
    period_key: str


def resolve_budget_notice_window(
    period: BudgetNoticePeriod | None,
    *,
    now: datetime | None = None,
    settings: BudgetResetSettings | None = None,
) -> BudgetNoticeWindow | None:
    if period != "monthly":
        return None
    resolved_settings: Final = settings or get_budget_reset_settings()
    raw_current_time: Final = now or datetime.now(timezone.utc)
    current_time: Final = (
        raw_current_time.replace(tzinfo=timezone.utc) if raw_current_time.tzinfo is None else raw_current_time
    ).astimezone(timezone.utc)
    next_reset_local: Final = get_next_standardized_reset_time(
        duration=MONTHLY_NOTICE_DURATION,
        current_time=current_time,
        timezone_str=resolved_settings.timezone,
        reset_time_of_day=resolved_settings.reset_time_of_day,
    )
    window_start_local: Final = get_budget_window_start(MONTHLY_NOTICE_DURATION, next_reset_local)
    window_start: Final = window_start_local.astimezone(timezone.utc)
    next_reset_at: Final = next_reset_local.astimezone(timezone.utc)
    return BudgetNoticeWindow(
        period=period,
        window_start=window_start,
        next_reset_at=next_reset_at,
        period_key=window_start.strftime("%Y-%m-%dT%H:%M:%SZ"),
    )


def budget_notice_counter_key(token: str, window: BudgetNoticeWindow) -> str:
    return f"spend:key_notice:{token}:{window.period}:{window.period_key}"
