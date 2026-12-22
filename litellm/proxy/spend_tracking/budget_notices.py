import hashlib
import math
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Final, Protocol, cast
from urllib.parse import quote

from litellm.caching.in_memory_cache import InMemoryCache
from litellm.proxy.spend_tracking.budget_notice_deliveries import (
    BudgetNoticeDeliveryStore,
    PrismaBudgetNoticeDeliveryStore,
)
from litellm.proxy.spend_tracking.budget_notice_windows import (
    BudgetNoticeWindow,
    budget_notice_counter_key,
    resolve_budget_notice_window,
)
from litellm.types.proxy.auth.user_api_key_auth import UserAPIKeyAuth
from litellm.types.proxy.budget_notice import (
    BUDGET_NOTICE_CODE,
    BUDGET_NOTICE_ERROR_TYPE,
    BUDGET_NOTICE_MONTHLY_WINDOW_DURATION,
    BUDGET_NOTICE_THRESHOLD_PLACEHOLDER,
    TEAM_BUDGET_NOTICE_PERIOD_KEY,
    TEAM_BUDGET_NOTICE_PREFIX_TEMPLATE_KEY,
    BudgetNotice,
    BudgetNoticeCandidate,
    BudgetNoticeThreshold,
    format_budget_notice_amount,
    read_budget_notice_period,
    read_budget_notice_prefix_template,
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


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _state_key(valid_token: UserAPIKeyAuth, candidate: BudgetNoticeCandidate) -> str | None:
    token: Final = valid_token.token
    if not token:
        return None
    return f"{_NOTIFICATION_STATE}:{_token_hash(token)}:{candidate.period_key}"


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

    team_metadata: Final = cast(Mapping[str, object] | None, valid_token.team_metadata)
    period = read_budget_notice_period(team_metadata.get(TEAM_BUDGET_NOTICE_PERIOD_KEY)) if team_metadata else None
    prefix_template: Final = (
        read_budget_notice_prefix_template(team_metadata.get(TEAM_BUDGET_NOTICE_PREFIX_TEMPLATE_KEY))
        if team_metadata
        else read_budget_notice_prefix_template(None)
    )
    notice_window: Final = resolve_budget_notice_window(period)
    if notice_window is not None:
        try:
            window_spend: Final = await _load_notice_window_spend(valid_token, notice_window)
        except Exception as e:  # noqa: BLE001  # notice tracking must not block otherwise valid model requests
            from litellm._logging import verbose_proxy_logger

            verbose_proxy_logger.warning("Unable to load the monthly budget notice spend window: %s", e)
            return None
        if window_spend is None or not math.isfinite(window_spend):
            return None
        return BudgetNoticeCandidate(
            spend=window_spend,
            thresholds=thresholds,
            source=source,
            period_key=f"monthly:{notice_window.period_key}",
            window_start=notice_window.window_start,
            prefix_template=prefix_template,
        )

    resolved_spend: Final = spend if spend is not None else await _load_key_spend(valid_token)
    if resolved_spend is None or not math.isfinite(resolved_spend):
        return None
    reset_at: Final = valid_token.budget_reset_at
    period_key: Final = (
        f"budget:{reset_at.astimezone(timezone.utc).isoformat()}" if isinstance(reset_at, datetime) else "lifetime"
    )
    return BudgetNoticeCandidate(
        spend=resolved_spend,
        thresholds=thresholds,
        source=source,
        period_key=period_key,
        prefix_template=prefix_template,
    )


async def _load_key_spend(valid_token: UserAPIKeyAuth) -> float | None:
    token: Final = valid_token.token
    if not token:
        return None
    from litellm.proxy.proxy_server import get_current_spend

    return await get_current_spend(
        counter_key=f"spend:key:{token}",
        fallback_spend=valid_token.spend or 0.0,
    )


async def _load_notice_window_spend(
    valid_token: UserAPIKeyAuth,
    window: BudgetNoticeWindow,
) -> float | None:
    token: Final = valid_token.token
    if not token:
        return None
    from litellm.proxy.db.spend_counter_reseed import SpendCounterReseed
    from litellm.proxy.proxy_server import prisma_client, spend_counter_cache

    return await SpendCounterReseed.coalesced_window(
        prisma_client=prisma_client,
        spend_counter_cache=spend_counter_cache,
        counter_key=budget_notice_counter_key(token, window),
        entity_type="Key",
        entity_id=token,
        window_duration=BUDGET_NOTICE_MONTHLY_WINDOW_DURATION,
        window_start=window.window_start,
    )


def _default_delivery_store() -> BudgetNoticeDeliveryStore | None:
    from litellm.proxy.proxy_server import prisma_client

    return None if prisma_client is None else PrismaBudgetNoticeDeliveryStore(prisma_client)


async def _claim_budget_notice(
    valid_token: UserAPIKeyAuth,
    candidate: BudgetNoticeCandidate,
    *,
    delivery_store: BudgetNoticeDeliveryStore | None,
) -> BudgetNotice | None:
    token: Final = valid_token.token
    state_key: Final = _state_key(valid_token, candidate)
    if not token or state_key is None:
        return None

    previous_state: Final = _read_state(state_key)
    spend_reset: Final = candidate.spend < previous_state.max_spend
    effective_notified: Final[frozenset[float]] = frozenset() if spend_reset else previous_state.notified_thresholds
    max_spend: Final = max(candidate.spend, previous_state.max_spend) if not spend_reset else candidate.spend
    crossed: Final = tuple(threshold for threshold in candidate.thresholds if threshold.amount <= candidate.spend)
    pending: Final = tuple(threshold for threshold in crossed if threshold.amount not in effective_notified)
    token_hash: Final = _token_hash(token)
    resolved_delivery_store: Final = delivery_store or _default_delivery_store()

    if spend_reset and resolved_delivery_store is not None and candidate.period_key == "lifetime":
        try:
            await resolved_delivery_store.clear(key_hash=token_hash, period_key=candidate.period_key)
        except Exception as e:  # noqa: BLE001  # notice persistence must not fail model requests
            from litellm._logging import verbose_proxy_logger

            verbose_proxy_logger.warning("Unable to clear lifetime budget notice delivery state: %s", e)
            return None

    if not pending:
        if spend_reset or max_spend != previous_state.max_spend:
            _BUDGET_NOTICE_STATE.set_cache(
                key=state_key,
                value=_BudgetNoticeState(max_spend=max_spend, notified_thresholds=effective_notified),
            )
        return None

    pending_keys: Final = tuple(format_budget_notice_amount(threshold.amount) for threshold in pending)

    async def _claim_pending_keys() -> frozenset[str] | None:
        if resolved_delivery_store is None:
            return frozenset(pending_keys)
        try:
            return await resolved_delivery_store.claim(
                key_hash=token_hash,
                period_key=candidate.period_key,
                thresholds=pending_keys,
            )
        except Exception as e:  # noqa: BLE001  # notice persistence must not fail model requests
            from litellm._logging import verbose_proxy_logger

            verbose_proxy_logger.warning("Unable to persist budget notice delivery state: %s", e)
            return None

    claimed_keys: Final = await _claim_pending_keys()
    if claimed_keys is None:
        return None

    claimed_thresholds: Final = tuple(
        threshold for threshold in pending if format_budget_notice_amount(threshold.amount) in claimed_keys
    )
    updated_notified: Final = effective_notified.union(item.amount for item in crossed)
    _BUDGET_NOTICE_STATE.set_cache(
        key=state_key,
        value=_BudgetNoticeState(max_spend=max_spend, notified_thresholds=updated_notified),
    )
    if not claimed_thresholds:
        return None

    threshold: Final[BudgetNoticeThreshold] = max(claimed_thresholds, key=lambda item: item.amount)
    return BudgetNotice(
        threshold=threshold.amount,
        spend=candidate.spend,
        source=candidate.source,
        content=threshold.content,
        period_key=candidate.period_key,
        prefix_template=candidate.prefix_template,
    )


async def resolve_budget_notice(
    valid_token: UserAPIKeyAuth,
    *,
    delivery_store: BudgetNoticeDeliveryStore | None = None,
) -> BudgetNotice | None:
    candidate: Final = valid_token.budget_notice_candidate
    if not isinstance(candidate, BudgetNoticeCandidate):
        return None
    if valid_token.budget_notice_resolved is True:
        existing_notice: Final = valid_token.budget_notice
        return existing_notice if isinstance(existing_notice, BudgetNotice) else None
    claimed_notice: Final = await _claim_budget_notice(
        valid_token=valid_token,
        candidate=candidate,
        delivery_store=delivery_store,
    )
    valid_token.budget_notice = claimed_notice
    valid_token.budget_notice_resolved = True
    return claimed_notice


def format_budget_notice_message(notice: BudgetNotice) -> str:
    prefix: Final = notice.prefix_template.replace(
        BUDGET_NOTICE_THRESHOLD_PLACEHOLDER,
        format_budget_notice_amount(notice.threshold),
    )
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


async def budget_notice_interruption(
    valid_token: UserAPIKeyAuth,
    *,
    route_type: str,
) -> "ProxyException | None":
    if route_type not in BUDGET_NOTICE_INFERENCE_ROUTE_TYPES:
        return None
    notice: Final = await resolve_budget_notice(valid_token)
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
