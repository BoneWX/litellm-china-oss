from typing import Final

from pydantic import TypeAdapter

from litellm.proxy._types import UserAPIKeyAuth
from litellm.proxy.common_request_processing import ProxyBaseLLMRequestProcessing
from litellm.types.proxy.budget_notice import BudgetNoticeCandidate, BudgetNoticeThreshold

_STRING_HEADERS: Final = TypeAdapter(dict[str, str])


def test_budget_notice_headers_reuse_the_same_claim_when_headers_are_rebuilt() -> None:
    valid_token: Final = UserAPIKeyAuth(token="budget-notice-header-test", spend=327.45)
    valid_token.budget_notice_candidate = BudgetNoticeCandidate(
        spend=327.45,
        thresholds=(
            BudgetNoticeThreshold(amount=100.0),
            BudgetNoticeThreshold(amount=300.0, content="，请及时充值"),
        ),
        source="team",
    )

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
