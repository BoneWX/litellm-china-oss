import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Final, Literal, TypeAlias, cast

BudgetNoticeSource: TypeAlias = Literal["team", "key"]

TEAM_BUDGET_NOTICE_THRESHOLDS_KEY: Final = "key_budget_notice_thresholds"
KEY_BUDGET_NOTICE_THRESHOLDS_KEY: Final = "budget_notice_thresholds"
KEY_INHERIT_TEAM_BUDGET_NOTICE_KEY: Final = "inherit_team_budget_notice"
MAX_BUDGET_NOTICE_THRESHOLDS: Final = 20
BUDGET_NOTICE_RESPONSE_HEADERS: Final = (
    "x-litellm-budget-notice",
    "x-litellm-budget-notice-spend",
    "x-litellm-budget-notice-source",
)


@dataclass(frozen=True, slots=True)
class BudgetNoticeCandidate:
    spend: float
    thresholds: tuple[float, ...]
    source: BudgetNoticeSource


@dataclass(frozen=True, slots=True)
class BudgetNotice:
    threshold: float
    spend: float
    source: BudgetNoticeSource


def _coerce_positive_amount(value: object) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError("budget notice thresholds must be numbers")
    try:
        amount: Final = float(value)
    except (OverflowError, ValueError) as exc:
        raise ValueError("budget notice thresholds must be finite numbers") from exc
    if not math.isfinite(amount) or amount <= 0:
        raise ValueError("budget notice thresholds must be positive finite numbers")
    return amount


def normalize_budget_notice_thresholds(value: object) -> tuple[float, ...]:
    if not isinstance(value, (list, tuple)):
        raise ValueError("budget notice thresholds must be a list of numbers")
    entries: Final = cast(Sequence[object], value)
    if len(entries) > MAX_BUDGET_NOTICE_THRESHOLDS:
        raise ValueError(f"at most {MAX_BUDGET_NOTICE_THRESHOLDS} budget notice thresholds are allowed")
    amounts: Final = tuple(_coerce_positive_amount(entry) for entry in entries)
    return tuple(sorted(set(amounts)))


def read_budget_notice_thresholds(value: object) -> tuple[float, ...]:
    try:
        return normalize_budget_notice_thresholds(value)
    except ValueError:
        return ()


def resolve_budget_notice_rule(
    key_metadata: Mapping[str, object] | None,
    team_metadata: Mapping[str, object] | None,
    *,
    has_team: bool,
) -> tuple[tuple[float, ...], BudgetNoticeSource | None]:
    key_metadata_dict: Final = key_metadata or {}
    inherit_team_notice_raw: Final = key_metadata_dict.get(KEY_INHERIT_TEAM_BUDGET_NOTICE_KEY, True)
    inherit_team_notice: Final = inherit_team_notice_raw if isinstance(inherit_team_notice_raw, bool) else True
    if not has_team or not inherit_team_notice:
        key_thresholds: Final = read_budget_notice_thresholds(key_metadata_dict.get(KEY_BUDGET_NOTICE_THRESHOLDS_KEY))
        return key_thresholds, "key" if key_thresholds else None

    team_metadata_dict: Final = team_metadata or {}
    team_thresholds: Final = read_budget_notice_thresholds(team_metadata_dict.get(TEAM_BUDGET_NOTICE_THRESHOLDS_KEY))
    return team_thresholds, "team" if team_thresholds else None


def format_budget_notice_amount(value: float) -> str:
    return format(value, ".15g")
