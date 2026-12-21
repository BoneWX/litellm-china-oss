from collections.abc import Mapping
from typing import Final
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import Request, Response
from pydantic import TypeAdapter

from litellm.proxy import common_request_processing
from litellm.proxy._types import UserAPIKeyAuth
from litellm.proxy.common_request_processing import ProxyBaseLLMRequestProcessing, ProxyConfig, ProxyRouteType
from litellm.proxy.utils import ProxyLogging
from litellm.types.proxy.budget_notice import BudgetNoticeCandidate, BudgetNoticeThreshold
from litellm.types.utils import ModelResponse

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


def test_native_warning_headers_override_conflicting_upstream_headers() -> None:
    valid_token: Final = UserAPIKeyAuth(token="budget-notice-native-header-test", spend=327.45)
    valid_token.budget_notice_candidate = BudgetNoticeCandidate(
        spend=327.45,
        thresholds=(BudgetNoticeThreshold(amount=300.0),),
        source="key",
    )

    headers: Final = _STRING_HEADERS.validate_python(
        ProxyBaseLLMRequestProcessing.get_custom_headers(  # pyright: ignore[reportUnknownMemberType]  # legacy helper returns an untyped dict
            user_api_key_dict=valid_token,
            budget_notice_client="codex",
            **{  # pyright: ignore[reportArgumentType]  # dynamic header kwargs intentionally test collision precedence
                "x-codex-primary-used-percent": "1",
                "x-codex-limit-name": "upstream-rate-limit",
            },
        )
    )

    assert headers["x-codex-primary-used-percent"] == "95"
    assert headers["x-codex-limit-name"] == "LiteLLM CNY 300 budget"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("route_type", "header_name", "expected"),
    [
        ("acompletion", "x-codex-primary-used-percent", "95"),
        ("aresponses", "x-codex-primary-used-percent", "95"),
        ("anthropic_messages", "anthropic-ratelimit-unified-status", "allowed_warning"),
    ],
)
async def test_common_request_processing_adds_native_client_warning_headers(
    monkeypatch: pytest.MonkeyPatch,
    route_type: ProxyRouteType,
    header_name: str,
    expected: str,
) -> None:
    valid_token: Final = UserAPIKeyAuth(token=f"native-warning-route-{route_type}", spend=150.0)
    valid_token.budget_notice_candidate = BudgetNoticeCandidate(
        spend=150.0,
        thresholds=(BudgetNoticeThreshold(amount=100.0),),
        source="key",
    )
    logging_obj: Final = MagicMock()
    logging_obj.litellm_call_id = "native-warning-call"
    logging_obj.defer_async_logging = False
    logging_obj._on_deferred_stream_complete = None
    logging_obj.cost_breakdown = None
    logging_obj.finalized_cost = None
    proxy_logging_obj: Final = MagicMock(spec=ProxyLogging)
    proxy_logging_obj.during_call_hook = AsyncMock(return_value=None)
    proxy_logging_obj.update_request_status = AsyncMock(return_value=None)

    async def echo_response(
        data: Mapping[str, object],
        user_api_key_dict: UserAPIKeyAuth,
        response: object,
    ) -> object:
        return response

    proxy_logging_obj.post_call_success_hook = AsyncMock(side_effect=echo_response)
    proxy_logging_obj.post_call_response_headers_hook = AsyncMock(return_value={})

    async def fake_route_request(**kwargs: object) -> object:  # kwargs-ok: test seam mirrors route_request's call shape
        async def call() -> ModelResponse:
            return ModelResponse(choices=[{"message": {"role": "assistant", "content": "ok"}}])

        return call()

    monkeypatch.setattr(common_request_processing, "route_request", fake_route_request)
    fastapi_response: Final = Response()
    result: Final = await ProxyBaseLLMRequestProcessing(
        data={"model": "test-model", "litellm_logging_obj": logging_obj}
    ).base_process_llm_request(
        request=Request(scope={"type": "http", "headers": []}),
        fastapi_response=fastapi_response,
        user_api_key_dict=valid_token,
        route_type=route_type,
        proxy_logging_obj=proxy_logging_obj,
        general_settings={},
        proxy_config=MagicMock(spec=ProxyConfig),
        select_data_generator=MagicMock(),
        is_streaming_request=False,
        skip_pre_call_logic=True,
    )

    assert isinstance(result, ModelResponse)
    assert fastapi_response.headers[header_name] == expected
