import hashlib
import math
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING, Final, Protocol, cast
from urllib.parse import quote

from litellm.caching.in_memory_cache import InMemoryCache
from litellm.types.proxy.auth.user_api_key_auth import UserAPIKeyAuth
from litellm.types.proxy.budget_notice import (
    BUDGET_NOTICE_CODE,
    BUDGET_NOTICE_ERROR_TYPE,
    BudgetNotice,
    BudgetNoticeCandidate,
    BudgetNoticeThreshold,
    format_budget_notice_amount,
    resolve_budget_notice_rule,
)

if TYPE_CHECKING:
    from litellm.proxy._types import ProxyException


BUDGET_NOTICE_INFERENCE_ROUTE_TYPES: Final[frozenset[str]] = frozenset(
    {
        "acompletion",
        "aresponses",
        "atext_completion",
        "acompact_responses",
        "agenerate_content",
        "agenerate_content_stream",
        "allm_passthrough_route",
        "anthropic_messages",
    }
)


@dataclass(frozen=True, slots=True)
class _BudgetNoticeState:
    max_spend: float
    notified_thresholds: frozenset[float]


class _StateCache(Protocol):
    def get_cache(self, key: str, **kwargs: object) -> object: ...

    def set_cache(self, key: str, value: object, **kwargs: object) -> None: ...


_BUDGET_NOTICE_STATE: Final[_StateCache] = cast(
    _StateCache,
    InMemoryCache(
        max_size_in_memory=10_000,
        default_ttl=10 * 365 * 24 * 60 * 60,
    ),
)
_NOTIFICATION_STATE: Final = "budget_notice_state"


def _state_key(valid_token: UserAPIKeyAuth) -> str | None:
    token: Final = valid_token.token
    if not token:
        return None
    token_hash: Final = hashlib.sha256(token.encode()).hexdigest()
    reset_at: Final = valid_token.budget_reset_at
    cycle: Final = reset_at.isoformat() if isinstance(reset_at, datetime) else "lifetime"
    return f"{_NOTIFICATION_STATE}:{token_hash}:{cycle}"


def _read_state(state_key: str) -> _BudgetNoticeState:
    cached: Final = _BUDGET_NOTICE_STATE.get_cache(key=state_key)
    if isinstance(cached, _BudgetNoticeState):
        return cached
    return _BudgetNoticeState(max_spend=0.0, notified_thresholds=frozenset())


async def prepare_budget_notice_candidate(
    valid_token: UserAPIKeyAuth,
    spend: float | None,
) -> BudgetNoticeCandidate | None:
    thresholds, source = resolve_budget_notice_rule(
        cast(Mapping[str, object] | None, valid_token.metadata),
        cast(Mapping[str, object] | None, valid_token.team_metadata),
        has_team=bool(valid_token.team_id),
    )
    if not thresholds or source is None:
        return None

    resolved_spend: Final = spend if spend is not None else await _load_key_spend(valid_token)
    if resolved_spend is None or not math.isfinite(resolved_spend):
        return None
    return BudgetNoticeCandidate(spend=resolved_spend, thresholds=thresholds, source=source)


async def _load_key_spend(valid_token: UserAPIKeyAuth) -> float | None:
    token: Final = valid_token.token
    if not token:
        return None
    from litellm.proxy.proxy_server import get_current_spend

    return await get_current_spend(
        counter_key=f"spend:key:{token}",
        fallback_spend=valid_token.spend or 0.0,
    )


def claim_budget_notice(
    valid_token: UserAPIKeyAuth,
    candidate: BudgetNoticeCandidate | None,
) -> BudgetNotice | None:
    if candidate is None:
        return None
    state_key: Final = _state_key(valid_token)
    if state_key is None:
        return None

    previous_state: Final = _read_state(state_key)
    spend_reset: Final = candidate.spend < previous_state.max_spend
    effective_notified: Final[frozenset[float]] = frozenset() if spend_reset else previous_state.notified_thresholds
    max_spend: Final = max(candidate.spend, previous_state.max_spend) if not spend_reset else candidate.spend
    crossed: Final = tuple(threshold for threshold in candidate.thresholds if threshold.amount <= candidate.spend)
    pending: Final = tuple(threshold for threshold in crossed if threshold.amount not in effective_notified)

    if not pending:
        if spend_reset or max_spend != previous_state.max_spend:
            _BUDGET_NOTICE_STATE.set_cache(
                key=state_key,
                value=_BudgetNoticeState(max_spend=max_spend, notified_thresholds=effective_notified),
            )
        return None

    threshold: Final[BudgetNoticeThreshold] = max(pending, key=lambda item: item.amount)
    updated_notified: Final = effective_notified.union(item.amount for item in crossed)
    _BUDGET_NOTICE_STATE.set_cache(
        key=state_key,
        value=_BudgetNoticeState(max_spend=max_spend, notified_thresholds=updated_notified),
    )
    return BudgetNotice(
        threshold=threshold.amount,
        spend=candidate.spend,
        source=candidate.source,
        content=threshold.content,
    )


def resolve_budget_notice(valid_token: UserAPIKeyAuth) -> BudgetNotice | None:
    candidate: Final = valid_token.budget_notice_candidate
    if not isinstance(candidate, BudgetNoticeCandidate):
        return None
    if valid_token.budget_notice_resolved is True:
        existing_notice: Final = valid_token.budget_notice
        return existing_notice if isinstance(existing_notice, BudgetNotice) else None
    claimed_notice: Final = claim_budget_notice(valid_token=valid_token, candidate=candidate)
    valid_token.budget_notice = claimed_notice
    valid_token.budget_notice_resolved = True
    return claimed_notice


def format_budget_notice_message(notice: BudgetNotice) -> str:
    prefix: Final = f"当前 Key 已达到 ￥{format_budget_notice_amount(notice.threshold)} 金额档位"
    return f"{prefix}，{notice.content}" if notice.content else prefix


def _budget_notice_headers(notice: BudgetNotice) -> dict[str, str]:
    return {
        "x-litellm-budget-notice": format_budget_notice_amount(notice.threshold),
        "x-litellm-budget-notice-spend": format_budget_notice_amount(notice.spend),
        "x-litellm-budget-notice-source": notice.source,
        "x-litellm-budget-notice-code": BUDGET_NOTICE_CODE,
        **({"x-litellm-budget-notice-content": quote(notice.content, safe="")} if notice.content else {}),
    }


def budget_notice_headers(valid_token: UserAPIKeyAuth) -> dict[str, str]:
    notice: Final = valid_token.budget_notice if valid_token.budget_notice_resolved is True else None
    if not isinstance(notice, BudgetNotice):
        return {}
    return _budget_notice_headers(notice)


def budget_notice_interruption(
    valid_token: UserAPIKeyAuth,
    *,
    route_type: str,
) -> "ProxyException | None":
    if route_type not in BUDGET_NOTICE_INFERENCE_ROUTE_TYPES:
        return None
    notice: Final = resolve_budget_notice(valid_token)
    if not isinstance(notice, BudgetNotice):
        return None

    from litellm.proxy._types import ProxyException

    interruption: Final = ProxyException(
        message=format_budget_notice_message(notice),
        type=BUDGET_NOTICE_ERROR_TYPE,
        param=None,
        code=400,
        headers={
            **_budget_notice_headers(notice),
            "x-should-retry": "false",
        },
        openai_code=BUDGET_NOTICE_CODE,
    )
    # Admin content may contain router error phrases. The client-facing notice must remain a non-retryable 400.
    interruption.code = "400"
    return interruption
