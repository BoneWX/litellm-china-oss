from typing import Final
from unittest.mock import AsyncMock

import pytest

from litellm.proxy import proxy_server
from litellm.proxy._types import UserAPIKeyAuth
from litellm.proxy.auth.auth_checks import (
    copy_user_api_key_auth_for_cache,
    virtual_key_budget_notice_check,
    virtual_key_max_budget_check,
)
from litellm.proxy.common_utils.user_api_key_cache import UserApiKeyCache
from litellm.proxy.spend_tracking.budget_notices import budget_notice_headers, prepare_budget_notice_candidate
from litellm.proxy.utils import ProxyLogging
from litellm.types.proxy.budget_notice import BudgetNotice, BudgetNoticeCandidate, BudgetNoticeThreshold


@pytest.mark.asyncio
async def test_budget_notice_prepares_candidate_without_blocking_the_request() -> None:
    valid_token: Final = UserAPIKeyAuth(
        token="budget-notice-auth-check",
        metadata={"budget_notice_thresholds": [100, 300]},
    )

    await virtual_key_budget_notice_check(
        valid_token=valid_token,
        route="/chat/completions",
        spend=150.0,
    )

    assert valid_token.budget_notice_candidate is not None
    assert valid_token.budget_notice_candidate.source == "key"
    assert valid_token.budget_notice is None
    assert valid_token.budget_notice_resolved is False
    assert budget_notice_headers(valid_token) == {}


@pytest.mark.asyncio
async def test_budget_notice_is_not_consumed_by_management_routes() -> None:
    valid_token: Final = UserAPIKeyAuth(
        token="budget-notice-management-route",
        metadata={"budget_notice_thresholds": [100]},
    )

    await virtual_key_budget_notice_check(
        valid_token=valid_token,
        route="/key/info",
        spend=150.0,
    )

    assert valid_token.budget_notice_candidate is None
    assert budget_notice_headers(valid_token) == {}


def test_copy_for_cache_strips_request_scoped_budget_notice_state() -> None:
    valid_token: Final = UserAPIKeyAuth(
        token="budget-notice-cache-copy",
    )
    valid_token.budget_notice_candidate = BudgetNoticeCandidate(
        spend=150.0,
        thresholds=(BudgetNoticeThreshold(amount=100.0),),
        source="key",
    )
    valid_token.budget_notice = BudgetNotice(
        threshold=100.0,
        spend=150.0,
        source="key",
        content="",
    )
    valid_token.budget_notice_resolved = True
    valid_token.budget_check_spend = 150.0

    copied = copy_user_api_key_auth_for_cache(valid_token)

    assert copied.budget_notice_candidate is None
    assert copied.budget_notice is None
    assert copied.budget_notice_resolved is False
    assert copied.budget_check_spend is None
    assert valid_token.budget_notice is not None


@pytest.mark.asyncio
async def test_hard_budget_check_reuses_its_spend_read_for_the_notice(monkeypatch: pytest.MonkeyPatch) -> None:
    get_spend = AsyncMock(return_value=6.0)
    monkeypatch.setattr(proxy_server, "get_current_spend", get_spend)
    valid_token: Final = UserAPIKeyAuth(
        token="budget-notice-shared-spend",
        spend=0.0,
        max_budget=10.0,
        metadata={"budget_notice_thresholds": [5]},
    )

    checked_spend: Final = await virtual_key_max_budget_check(
        valid_token=valid_token,
        proxy_logging_obj=ProxyLogging(user_api_key_cache=UserApiKeyCache()),
    )
    candidate: Final = await prepare_budget_notice_candidate(valid_token, spend=valid_token.budget_check_spend)

    assert checked_spend == 6.0
    assert valid_token.budget_check_spend == 6.0
    assert candidate is not None
    assert candidate.spend == 6.0
    assert get_spend.await_count == 1
