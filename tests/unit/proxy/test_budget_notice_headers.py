from typing import Final
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import Request
from pydantic import TypeAdapter

from litellm.proxy._types import ProxyException, UserAPIKeyAuth
from litellm.proxy.common_request_processing import ProxyBaseLLMRequestProcessing, ProxyConfig
from litellm.proxy.spend_tracking.budget_notices import budget_notice_interruption
from litellm.proxy.utils import ProxyLogging
from litellm.types.proxy.budget_notice import BudgetNoticeCandidate, BudgetNoticeThreshold

_STRING_HEADERS: Final = TypeAdapter(dict[str, str])


@pytest.mark.asyncio
async def test_budget_notice_headers_reuse_the_same_claim_when_headers_are_rebuilt() -> None:
    valid_token: Final = UserAPIKeyAuth(token="budget-notice-header-test", spend=327.45)
    valid_token.budget_notice_candidate = BudgetNoticeCandidate(
        spend=327.45,
        thresholds=(
            BudgetNoticeThreshold(amount=100.0),
            BudgetNoticeThreshold(amount=300.0, content="，请及时充值"),
        ),
        source="team",
    )
    assert await budget_notice_interruption(valid_token, route_type="acompletion") is not None

    first_headers = _STRING_HEADERS.validate_python(
        ProxyBaseLLMRequestProcessing.get_custom_headers(  # pyright: ignore[reportUnknownMemberType]  # legacy helper returns an untyped dict
            user_api_key_dict=valid_token
        )
    )
    second_headers = _STRING_HEADERS.validate_python(
        ProxyBaseLLMRequestProcessing.get_custom_headers(  # pyright: ignore[reportUnknownMemberType]  # legacy helper returns an untyped dict
            user_api_key_dict=valid_token
        )
    )

    expected = {
        "x-litellm-budget-notice": "300",
        "x-litellm-budget-notice-spend": "327.45",
        "x-litellm-budget-notice-source": "team",
        "x-litellm-budget-notice-code": "notice",
        "x-litellm-budget-notice-content": "%EF%BC%8C%E8%AF%B7%E5%8F%8A%E6%97%B6%E5%85%85%E5%80%BC",
    }
    assert {key: first_headers[key] for key in expected} == expected
    assert {key: second_headers[key] for key in expected} == expected


@pytest.mark.asyncio
async def test_budget_notice_interruption_stops_before_guardrails_and_upstream_routing(monkeypatch) -> None:
    processing_obj = ProxyBaseLLMRequestProcessing(data={"model": "gpt-test"})
    request = MagicMock(spec=Request)
    request.headers = {}
    monkeypatch.setattr(
        "litellm.proxy.common_request_processing.add_litellm_data_to_request",
        AsyncMock(return_value={"model": "gpt-test", "messages": [{"role": "user", "content": "hi"}]}),
    )
    proxy_logging_obj = MagicMock(spec=ProxyLogging)
    proxy_logging_obj.pre_call_hook = AsyncMock(
        return_value={"model": "gpt-test", "messages": [{"role": "user", "content": "hi"}]}
    )
    valid_token = UserAPIKeyAuth(token="budget-notice-preflight-test", spend=1.5)
    valid_token.budget_notice_candidate = BudgetNoticeCandidate(
        spend=1.5,
        thresholds=(BudgetNoticeThreshold(amount=1.5, content="请及时充值"),),
        source="key",
    )

    with pytest.raises(ProxyException) as exc_info:
        await processing_obj.common_processing_pre_call_logic(
            request=request,
            general_settings={},
            user_api_key_dict=valid_token,
            proxy_logging_obj=proxy_logging_obj,
            proxy_config=MagicMock(spec=ProxyConfig),
            route_type="acompletion",
        )

    assert exc_info.value.code == "400"
    assert exc_info.value.to_dict()["code"] == "notice"
    assert exc_info.value.message == "当前 Key 已达到 ￥1.5 金额档位，请及时充值"
    proxy_logging_obj.pre_call_hook.assert_not_awaited()


@pytest.mark.asyncio
async def test_budget_notice_is_not_consumed_before_request_validation() -> None:
    valid_token = UserAPIKeyAuth(token="budget-notice-invalid-request-test", spend=1.5)
    valid_token.budget_notice_candidate = BudgetNoticeCandidate(
        spend=1.5,
        thresholds=(BudgetNoticeThreshold(amount=1.5),),
        source="key",
    )
    processing_obj = ProxyBaseLLMRequestProcessing(data={"model": {"invalid": True}})

    with pytest.raises(ProxyException) as exc_info:
        await processing_obj.common_processing_pre_call_logic(
            request=MagicMock(spec=Request),
            general_settings={},
            user_api_key_dict=valid_token,
            proxy_logging_obj=MagicMock(spec=ProxyLogging),
            proxy_config=MagicMock(spec=ProxyConfig),
            route_type="acompletion",
        )

    assert exc_info.value.code == "400"
    assert exc_info.value.message == "'model' must be a string."
    assert valid_token.budget_notice_resolved is False
