import math
import unicodedata
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Final, Literal, TypeAlias, cast

from pydantic import BaseModel, ConfigDict, Field, field_validator

BudgetNoticeSource: TypeAlias = Literal["team", "key"]

TEAM_BUDGET_NOTICE_THRESHOLDS_KEY: Final = "key_budget_notice_thresholds"
KEY_BUDGET_NOTICE_THRESHOLDS_KEY: Final = "budget_notice_thresholds"
KEY_INHERIT_TEAM_BUDGET_NOTICE_KEY: Final = "inherit_team_budget_notice"
MAX_BUDGET_NOTICE_THRESHOLDS: Final = 20
MAX_BUDGET_NOTICE_CONTENT_LENGTH: Final = 120
BUDGET_NOTICE_CODE: Final = "notice"
BUDGET_NOTICE_BEGIN_MARKER: Final = "<!-- litellm-budget-notice:begin -->"
BUDGET_NOTICE_END_MARKER: Final = "<!-- litellm-budget-notice:end -->"
BUDGET_NOTICE_RESPONSE_HEADERS: Final = (
    "x-litellm-budget-notice",
    "x-litellm-budget-notice-spend",
    "x-litellm-budget-notice-source",
    "x-litellm-budget-notice-code",
    "x-litellm-budget-notice-content",
)


class BudgetNoticeThreshold(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    amount: float
    content: str = Field(default="", max_length=MAX_BUDGET_NOTICE_CONTENT_LENGTH)

    @field_validator("amount", mode="before")
    @classmethod
    def validate_amount(cls, value: object) -> float:
        return _coerce_positive_amount(value)

    @field_validator("content", mode="before")
    @classmethod
    def validate_content(cls, value: object) -> str:
        if value is None:
            return ""
        if not isinstance(value, str):
            raise ValueError("budget notice content must be a string")
        if any(unicodedata.category(character) in {"Cc", "Zl", "Zp"} for character in value):
            raise ValueError("budget notice content cannot contain control characters")
        if BUDGET_NOTICE_BEGIN_MARKER in value or BUDGET_NOTICE_END_MARKER in value:
            raise ValueError("budget notice content cannot contain reserved notice markers")
        content: Final = value.strip()
        if len(content) > MAX_BUDGET_NOTICE_CONTENT_LENGTH:
            raise ValueError(f"budget notice content must be at most {MAX_BUDGET_NOTICE_CONTENT_LENGTH} characters")
        return content


@dataclass(frozen=True, slots=True)
class BudgetNoticeCandidate:
    spend: float
    thresholds: tuple[BudgetNoticeThreshold, ...]
    source: BudgetNoticeSource


@dataclass(frozen=True, slots=True)
class BudgetNotice:
    threshold: float
    spend: float
    source: BudgetNoticeSource
    content: str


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


def _threshold_from_entry(entry: object) -> BudgetNoticeThreshold:
    if isinstance(entry, BudgetNoticeThreshold):
        return entry
    if isinstance(entry, Mapping):
        return BudgetNoticeThreshold.model_validate(entry)
    if isinstance(entry, (list, tuple)):
        raise ValueError("budget notice threshold entries must be numbers or objects")
    return BudgetNoticeThreshold(amount=cast(float, entry), content="")


def normalize_budget_notice_thresholds(value: object) -> tuple[BudgetNoticeThreshold, ...]:
    if not isinstance(value, (list, tuple)):
        raise ValueError("budget notice thresholds must be a list")
    entries: Final = cast(Sequence[object], value)
    if len(entries) > MAX_BUDGET_NOTICE_THRESHOLDS:
        raise ValueError(f"at most {MAX_BUDGET_NOTICE_THRESHOLDS} budget notice thresholds are allowed")
    parsed: Final = tuple(_threshold_from_entry(entry) for entry in entries)
    by_amount: Final = {threshold.amount: threshold for threshold in parsed}
    return tuple(by_amount[amount] for amount in sorted(by_amount))


def read_budget_notice_thresholds(value: object) -> tuple[BudgetNoticeThreshold, ...]:
    try:
        return normalize_budget_notice_thresholds(value)
    except ValueError:
        return ()


def resolve_budget_notice_rule(
    key_metadata: Mapping[str, object] | None,
    team_metadata: Mapping[str, object] | None,
    *,
    has_team: bool,
) -> tuple[tuple[BudgetNoticeThreshold, ...], BudgetNoticeSource | None]:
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
