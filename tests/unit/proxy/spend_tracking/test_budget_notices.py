from datetime import datetime, timezone
from itertools import count
from typing import Final, cast
from unittest.mock import AsyncMock

import pytest
from pydantic import TypeAdapter, ValidationError

from litellm.caching.in_memory_cache import InMemoryCache
from litellm.proxy._types import NewTeamRequest, PatchTeamRequest, UpdateKeyRequest, UpdateTeamRequest, UserAPIKeyAuth
from litellm.proxy.litellm_pre_call_utils import LiteLLMProxyRequestSetup
from litellm.proxy.spend_tracking import budget_notices as budget_notices_module
from litellm.proxy.spend_tracking.budget_notices import (
    budget_notice_headers,
    budget_notice_interruption,
    format_budget_notice_message,
    prepare_budget_notice_candidate,
    resolve_budget_notice,
)
from litellm.types.proxy.budget_notice import (
    BUDGET_NOTICE_DEFAULT_PREFIX_TEMPLATE,
    BUDGET_NOTICE_PERIOD_METADATA_KEY,
    BUDGET_NOTICE_THRESHOLD_PLACEHOLDER,
    BudgetNotice,
    BudgetNoticeCandidate,
    BudgetNoticeThreshold,
    normalize_budget_notice_prefix_template,
    normalize_budget_notice_thresholds,
    read_budget_notice_thresholds,
    resolve_budget_notice_rule,
)

_TOKENS: Final = count()
_METADATA: Final = TypeAdapter(dict[str, object])


class _DeliveryStore:
    def __init__(self) -> None:
        self.delivered: set[tuple[str, str, str]] = set()

    async def claim(
        self,
        *,
        key_hash: str,
        period_key: str,
        thresholds: tuple[str, ...],
    ) -> frozenset[str]:
        claimed = frozenset(
            threshold for threshold in thresholds if (key_hash, period_key, threshold) not in self.delivered
        )
        self.delivered.update((key_hash, period_key, threshold) for threshold in claimed)
        return claimed

    async def clear(self, *, key_hash: str, period_key: str) -> None:
        self.delivered = {entry for entry in self.delivered if entry[:2] != (key_hash, period_key)}


def _token(
    metadata: dict[str, object] | None = None,
    team_id: str | None = None,
    team_metadata: dict[str, object] | None = None,
) -> UserAPIKeyAuth:
    token = f"budget-notice-test-{next(_TOKENS)}"
    return UserAPIKeyAuth(
        token=token,
        metadata=metadata or {},
        team_id=team_id,
        team_metadata=team_metadata,
    )


def _typed_metadata(metadata: object) -> dict[str, object]:
    return _METADATA.validate_python(metadata)


def _tier(amount: float, content: str = "") -> BudgetNoticeThreshold:
    return BudgetNoticeThreshold(amount=amount, content=content)


async def _claim(
    valid_token: UserAPIKeyAuth,
    candidate: BudgetNoticeCandidate | None,
    store: _DeliveryStore,
) -> BudgetNotice | None:
    valid_token.budget_notice_candidate = candidate
    valid_token.budget_notice_resolved = False
    return await resolve_budget_notice(valid_token, delivery_store=store)


def test_normalize_thresholds_sorts_and_deduplicates() -> None:
    thresholds: Final = normalize_budget_notice_thresholds(
        [
            300,
            100,
            {"amount": 300, "content": " 请及时充值 "},
            100.0,
        ]
    )

    assert thresholds == (
        BudgetNoticeThreshold(amount=100.0),
        BudgetNoticeThreshold(amount=300.0, content="请及时充值"),
    )


@pytest.mark.parametrize(
    "value",
    [
        [0],
        [-1],
        [True],
        ["100"],
        [float("nan")],
        [float("inf")],
        [10**400],
        [{"amount": 0}],
        list(range(1, 22)),
    ],
)
def test_normalize_thresholds_rejects_invalid_values(value: object) -> None:
    with pytest.raises(ValueError):
        normalize_budget_notice_thresholds(value)


def test_stored_overflowing_threshold_is_safely_ignored() -> None:
    assert read_budget_notice_thresholds([10**400]) == ()


def test_prefix_template_accepts_a_complete_custom_sentence_and_rejects_invalid_templates() -> None:
    assert normalize_budget_notice_prefix_template(" 提醒：该 Key 累计消费已达到 ￥${threshold} ") == (
        "提醒：该 Key 累计消费已达到 ￥${threshold}"
    )
    assert normalize_budget_notice_prefix_template("") is None
    assert normalize_budget_notice_prefix_template("   ") is None
    for invalid in ("固定文案", "金额 ${amount}", "${threshold} ${amount}", "a" * 201, "${threshold}\n下一行"):
        with pytest.raises(ValueError):
            normalize_budget_notice_prefix_template(invalid)


def test_builtin_prefix_template_matches_the_fixed_default_wording() -> None:
    assert BUDGET_NOTICE_DEFAULT_PREFIX_TEMPLATE == f"当前 Key 已达到 ￥{BUDGET_NOTICE_THRESHOLD_PLACEHOLDER} 金额档位"


@pytest.mark.parametrize(
    "entry",
    [
        {"amount": 100, "content": "第一行\n第二行"},
        {"amount": 100, "content": "前文\u2028后文"},
        {"amount": 100, "content": "前文\u2029后文"},
        {"amount": 100, "content": "a" * 121},
        {"amount": 100, "content": 5},
        {"amount": 100, "unexpected": True},
    ],
)
def test_normalize_thresholds_rejects_invalid_content_and_fields(entry: object) -> None:
    with pytest.raises(ValueError):
        normalize_budget_notice_thresholds([entry])


@pytest.mark.parametrize(
    ("key_metadata", "team_metadata", "has_team", "expected"),
    [
        ({}, {"key_budget_notice_thresholds": [100, 300]}, True, ((_tier(100), _tier(300)), "team")),
        (
            {
                "budget_notice_thresholds": [{"amount": 50, "content": "请关注余额"}],
                "inherit_team_budget_notice": False,
            },
            {"key_budget_notice_thresholds": [100, 300]},
            True,
            ((_tier(50, "请关注余额"),), "key"),
        ),
        (
            {"budget_notice_thresholds": [50]},
            {"key_budget_notice_thresholds": [100, 300]},
            True,
            ((_tier(100), _tier(300)), "team"),
        ),
        (
            {"budget_notice_thresholds": [50]},
            {"key_budget_notice_thresholds": [100, 300]},
            False,
            ((_tier(50),), "key"),
        ),
        ({"budget_notice_thresholds": [50]}, {}, True, ((), None)),
        ({}, {"key_budget_notice_thresholds": "invalid"}, True, ((), None)),
    ],
)
def test_resolve_rule_uses_team_default_or_key_override_without_merging(
    key_metadata: dict[str, object],
    team_metadata: dict[str, object],
    has_team: bool,
    expected: tuple[tuple[BudgetNoticeThreshold, ...], str | None],
) -> None:
    assert resolve_budget_notice_rule(key_metadata, team_metadata, has_team=has_team) == expected


@pytest.mark.asyncio
async def test_claims_highest_crossed_threshold_then_does_not_repeat() -> None:
    store = _DeliveryStore()
    valid_token = _token(
        metadata={
            "budget_notice_thresholds": [
                {"amount": 100, "content": "请关注余额"},
                {"amount": 300, "content": "请及时充值"},
            ]
        }
    )

    first_candidate = await prepare_budget_notice_candidate(valid_token, spend=350.0)
    first_notice: Final = await _claim(valid_token, first_candidate, store)
    next_candidate = await prepare_budget_notice_candidate(valid_token, spend=400.0)

    assert first_notice == BudgetNotice(
        threshold=300.0,
        spend=350.0,
        source="key",
        content="请及时充值",
    )
    assert await _claim(valid_token, next_candidate, store) is None


@pytest.mark.asyncio
async def test_claims_each_successive_tier_once() -> None:
    store = _DeliveryStore()
    valid_token = _token(metadata={"budget_notice_thresholds": [100, 300]})

    first = await _claim(
        valid_token,
        await prepare_budget_notice_candidate(valid_token, spend=100.0),
        store,
    )
    second = await _claim(
        valid_token,
        await prepare_budget_notice_candidate(valid_token, spend=300.0),
        store,
    )

    assert first is not None and first.threshold == 100.0
    assert second is not None and second.threshold == 300.0


@pytest.mark.asyncio
async def test_spend_reset_rearms_thresholds() -> None:
    store = _DeliveryStore()
    valid_token = _token(metadata={"budget_notice_thresholds": [100]})
    initial: Final = await _claim(
        valid_token,
        await prepare_budget_notice_candidate(valid_token, spend=150.0),
        store,
    )
    after_reset_candidate = await prepare_budget_notice_candidate(valid_token, spend=50.0)
    await _claim(valid_token, after_reset_candidate, store)
    rearmed: Final = await _claim(
        valid_token,
        await prepare_budget_notice_candidate(valid_token, spend=100.0),
        store,
    )

    assert initial is not None and initial.threshold == 100.0
    assert rearmed is not None and rearmed.threshold == 100.0


@pytest.mark.asyncio
async def test_team_threshold_requires_key_inheritance_and_reports_source() -> None:
    store = _DeliveryStore()
    valid_token = _token(
        team_id="team-1",
        team_metadata={"key_budget_notice_thresholds": [{"amount": 100, "content": "团队提醒"}]},
    )
    candidate = await prepare_budget_notice_candidate(valid_token, spend=100.0)
    notice = await _claim(valid_token, candidate, store)

    assert notice == BudgetNotice(threshold=100.0, spend=100.0, source="team", content="团队提醒")


@pytest.mark.asyncio
async def test_monthly_team_notice_reads_window_spend_instead_of_lifetime_key_spend(monkeypatch) -> None:
    window_spend = AsyncMock(return_value=150.0)
    monkeypatch.setattr(budget_notices_module, "_load_notice_window_spend", window_spend)
    valid_token = _token(
        team_id="team-monthly",
        team_metadata={
            "key_budget_notice_period": "monthly",
            "key_budget_notice_prefix_template": "提醒：该 Key 本月消费已达到 ￥${threshold}",
            "key_budget_notice_thresholds": [100],
        },
    )

    candidate = await prepare_budget_notice_candidate(valid_token, spend=9_999.0)

    assert candidate is not None
    assert candidate.spend == 150.0
    assert candidate.window_start is not None
    assert candidate.period_key.startswith("monthly:")
    assert candidate.prefix_template == "提醒：该 Key 本月消费已达到 ￥${threshold}"
    window_spend.assert_awaited_once()
    assert valid_token.budget_notice_candidate is None


@pytest.mark.asyncio
async def test_team_prefix_template_replaces_the_entire_default_reminder_opening() -> None:
    valid_token = _token(
        team_id="team-template",
        team_metadata={
            "key_budget_notice_prefix_template": "注意：该 Key 累计消费已达到 ￥${threshold}",
            "key_budget_notice_thresholds": [{"amount": 2.5, "content": "请优化用量"}],
        },
    )
    valid_token.budget_notice_candidate = await prepare_budget_notice_candidate(valid_token, spend=3.0)

    interruption = await budget_notice_interruption(valid_token, route_type="acompletion")

    assert interruption is not None
    assert interruption.message == "注意：该 Key 累计消费已达到 ￥2.5，请优化用量"


def test_monthly_notice_period_is_carried_to_cost_tracking_metadata() -> None:
    valid_token = UserAPIKeyAuth(
        token="notice-period-metadata-test",
        team_id="team-1",
        team_metadata={
            "key_budget_notice_period": "monthly",
            "key_budget_notice_thresholds": [100],
        },
    )
    data: dict[str, object] = {"metadata": {BUDGET_NOTICE_PERIOD_METADATA_KEY: "spoofed"}}

    LiteLLMProxyRequestSetup.add_user_api_key_auth_to_request_metadata(
        data=data,
        user_api_key_dict=valid_token,
        _metadata_variable_name="metadata",
    )

    assert _typed_metadata(data["metadata"])[BUDGET_NOTICE_PERIOD_METADATA_KEY] == "monthly"

    valid_token.team_metadata = {}
    LiteLLMProxyRequestSetup.add_user_api_key_auth_to_request_metadata(
        data=data,
        user_api_key_dict=valid_token,
        _metadata_variable_name="metadata",
    )

    assert BUDGET_NOTICE_PERIOD_METADATA_KEY not in _typed_metadata(data["metadata"])


@pytest.mark.asyncio
async def test_monthly_delivery_survives_in_memory_cache_loss_and_rearms_in_the_next_month(monkeypatch) -> None:
    store = _DeliveryStore()
    token = "budget-notice-monthly-restart"
    thresholds = (_tier(100),)
    first_period = BudgetNoticeCandidate(
        spend=150.0,
        thresholds=thresholds,
        source="team",
        period_key="monthly:2026-12-01T00:00:00Z",
        window_start=datetime(2026, 12, 1, tzinfo=timezone.utc),
    )
    first = UserAPIKeyAuth(token=token)
    first.budget_notice_candidate = first_period
    first.budget_notice_resolved = False

    assert await resolve_budget_notice(first, delivery_store=store) is not None

    monkeypatch.setattr(budget_notices_module, "_BUDGET_NOTICE_STATE", InMemoryCache())
    after_restart = UserAPIKeyAuth(token=token)
    after_restart.budget_notice_candidate = first_period
    after_restart.budget_notice_resolved = False
    assert await resolve_budget_notice(after_restart, delivery_store=store) is None

    next_period = BudgetNoticeCandidate(
        spend=150.0,
        thresholds=thresholds,
        source="team",
        period_key="monthly:2027-01-01T00:00:00Z",
        window_start=datetime(2027, 1, 1, tzinfo=timezone.utc),
    )
    next_month = UserAPIKeyAuth(token=token)
    next_month.budget_notice_candidate = next_period
    next_month.budget_notice_resolved = False
    assert await resolve_budget_notice(next_month, delivery_store=store) is not None


@pytest.mark.asyncio
async def test_no_threshold_configuration_has_no_candidate_or_header() -> None:
    valid_token = _token(metadata={"inherit_team_budget_notice": False})

    assert await prepare_budget_notice_candidate(valid_token, spend=1_000_000.0) is None
    assert budget_notice_headers(valid_token) == {}


@pytest.mark.asyncio
async def test_headers_are_ascii_machine_readable_values() -> None:
    valid_token = _token()
    valid_token.budget_notice_candidate = BudgetNoticeCandidate(
        spend=327.45,
        thresholds=(_tier(100), _tier(300, "，请及时充值")),
        source="team",
    )
    assert await budget_notice_interruption(valid_token, route_type="acompletion") is not None

    expected = {
        "x-litellm-budget-notice": "300",
        "x-litellm-budget-notice-spend": "327.45",
        "x-litellm-budget-notice-source": "team",
        "x-litellm-budget-notice-code": "notice",
        "x-litellm-budget-notice-content": "%EF%BC%8C%E8%AF%B7%E5%8F%8A%E6%97%B6%E5%85%85%E5%80%BC",
    }
    assert budget_notice_headers(valid_token) == expected
    assert budget_notice_headers(valid_token) == expected


@pytest.mark.asyncio
async def test_headers_omit_content_when_the_tier_has_no_extra_message() -> None:
    valid_token = _token()
    valid_token.budget_notice_candidate = BudgetNoticeCandidate(
        spend=150.0,
        thresholds=(_tier(100),),
        source="key",
    )
    assert await budget_notice_interruption(valid_token, route_type="acompletion") is not None

    headers: Final = budget_notice_headers(valid_token)

    assert headers["x-litellm-budget-notice-code"] == "notice"
    assert "x-litellm-budget-notice-content" not in headers


@pytest.mark.asyncio
async def test_building_headers_does_not_consume_an_unresolved_notice() -> None:
    valid_token = _token()
    valid_token.budget_notice_candidate = BudgetNoticeCandidate(
        spend=150.0,
        thresholds=(_tier(100),),
        source="key",
    )

    assert budget_notice_headers(valid_token) == {}
    assert valid_token.budget_notice_resolved is False
    assert await budget_notice_interruption(valid_token, route_type="acompletion") is not None


@pytest.mark.parametrize(
    ("content", "expected"),
    [
        ("", "当前 Key 已达到 ￥1.5 金额档位"),
        ("请及时充值", "当前 Key 已达到 ￥1.5 金额档位，请及时充值"),
    ],
)
def test_message_starts_with_the_fixed_prefix_and_appends_admin_content(content: str, expected: str) -> None:
    notice = BudgetNotice(threshold=1.5, spend=1.8, source="key", content=content)

    assert format_budget_notice_message(notice) == expected


@pytest.mark.asyncio
@pytest.mark.parametrize("route_type", ["aembedding", "aget_responses"])
async def test_non_inference_routes_do_not_consume_the_notice(route_type: str) -> None:
    valid_token = _token(metadata={"budget_notice_thresholds": [100]})
    valid_token.budget_notice_candidate = await prepare_budget_notice_candidate(valid_token, spend=150.0)

    assert await budget_notice_interruption(valid_token, route_type=route_type) is None
    assert valid_token.budget_notice_resolved is False
    assert await budget_notice_interruption(valid_token, route_type="acompletion") is not None


@pytest.mark.asyncio
async def test_interruption_returns_the_highest_pending_tier_once_with_retry_disabled() -> None:
    valid_token = _token(
        metadata={
            "budget_notice_thresholds": [
                {"amount": 1.0, "content": "请关注余额"},
                {"amount": 1.5, "content": "请及时充值"},
            ]
        }
    )
    valid_token.budget_notice_candidate = await prepare_budget_notice_candidate(valid_token, spend=2.0)

    interruption = await budget_notice_interruption(valid_token, route_type="acompletion")

    assert interruption is not None
    assert interruption.code == "400"
    assert interruption.openai_code == "notice"
    assert interruption.type == "budget_notice"
    assert interruption.param is None
    assert interruption.message == "当前 Key 已达到 ￥1.5 金额档位，请及时充值"
    assert interruption.headers == {
        "x-litellm-budget-notice": "1.5",
        "x-litellm-budget-notice-spend": "2",
        "x-litellm-budget-notice-source": "key",
        "x-litellm-budget-notice-code": "notice",
        "x-litellm-budget-notice-content": "%E8%AF%B7%E5%8F%8A%E6%97%B6%E5%85%85%E5%80%BC",
        "x-should-retry": "false",
    }

    valid_token.budget_notice_resolved = False
    valid_token.budget_notice_candidate = await prepare_budget_notice_candidate(valid_token, spend=2.0)

    assert await budget_notice_interruption(valid_token, route_type="acompletion") is None


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "route_type",
    [
        "acompletion",
        "aresponses",
        "atext_completion",
        "acompact_responses",
        "agenerate_content",
        "agenerate_content_stream",
        "allm_passthrough_route",
        "anthropic_messages",
    ],
)
async def test_each_model_route_returns_the_pending_notice(route_type: str) -> None:
    valid_token = _token(metadata={"budget_notice_thresholds": [100]})
    valid_token.budget_notice_candidate = await prepare_budget_notice_candidate(valid_token, spend=150.0)

    interruption = await budget_notice_interruption(valid_token, route_type=route_type)

    assert interruption is not None
    assert interruption.code == "400"
    assert interruption.to_dict()["code"] == "notice"


@pytest.mark.asyncio
async def test_admin_content_cannot_change_the_interruption_status_code() -> None:
    valid_token = _token(
        metadata={
            "budget_notice_thresholds": [
                {"amount": 100, "content": "No healthy deployment available"},
            ]
        }
    )
    valid_token.budget_notice_candidate = await prepare_budget_notice_candidate(valid_token, spend=150.0)

    interruption = await budget_notice_interruption(valid_token, route_type="acompletion")

    assert interruption is not None
    assert interruption.code == "400"
    assert interruption.message == "当前 Key 已达到 ￥100 金额档位，No healthy deployment available"


def test_key_update_request_normalizes_managed_notice_fields() -> None:
    request: Final = UpdateKeyRequest.model_validate(
        {
            "key": "sk-test",
            "budget_notice_thresholds": [
                300,
                {"amount": 100, "content": " 请关注余额 "},
                {"amount": 300, "content": "请及时充值"},
            ],
            "inherit_team_budget_notice": False,
        }
    )

    assert request.budget_notice_thresholds == [
        _tier(100, "请关注余额"),
        _tier(300, "请及时充值"),
    ]
    assert request.inherit_team_budget_notice is False


@pytest.mark.parametrize("value", [[0], [-1], [True], ["100"], [float("nan")], [10**400], list(range(1, 22))])
def test_key_update_request_rejects_invalid_notice_thresholds(value: list[object]) -> None:
    with pytest.raises(ValidationError):
        UpdateKeyRequest(key="sk-test", budget_notice_thresholds=cast(list[BudgetNoticeThreshold], value))


def test_team_requests_normalize_notice_metadata_and_reject_invalid_values() -> None:
    created: Final = NewTeamRequest(
        metadata={
            "key_budget_notice_thresholds": [
                300,
                {"amount": 100, "content": " 请关注余额 "},
                {"amount": 300, "content": "请及时充值"},
            ]
        }
    )
    updated: Final = UpdateTeamRequest(
        team_id="team-1",
        metadata={"key_budget_notice_thresholds": [200, 50]},
    )

    created_metadata: Final[object] = cast(object, created.metadata)  # pyright: ignore[reportUnknownMemberType]  # legacy untyped metadata field
    updated_metadata: Final[object] = cast(object, updated.metadata)  # pyright: ignore[reportUnknownMemberType]  # legacy untyped metadata field

    assert _typed_metadata(created_metadata) == {
        "key_budget_notice_thresholds": [
            {"amount": 100.0, "content": "请关注余额"},
            {"amount": 300.0, "content": "请及时充值"},
        ]
    }
    assert _typed_metadata(updated_metadata) == {
        "key_budget_notice_thresholds": [
            {"amount": 50.0, "content": ""},
            {"amount": 200.0, "content": ""},
        ]
    }

    with pytest.raises(ValidationError):
        UpdateTeamRequest(team_id="team-1", metadata={"key_budget_notice_thresholds": [0]})
    with pytest.raises(ValidationError):
        NewTeamRequest(metadata={"key_budget_notice_thresholds": [10**400]})


def test_team_requests_accept_monthly_notice_period_and_reject_unknown_values() -> None:
    created: Final = NewTeamRequest(
        metadata={
            "key_budget_notice_period": "monthly",
            "key_budget_notice_prefix_template": " 注意：已达到 ￥${threshold} ",
            "key_budget_notice_thresholds": [100],
        }
    )
    updated: Final = UpdateTeamRequest(
        team_id="team-1",
        metadata={"key_budget_notice_period": None},
    )

    assert _typed_metadata(cast(object, created.metadata))["key_budget_notice_period"] == "monthly"
    assert _typed_metadata(cast(object, created.metadata))["key_budget_notice_prefix_template"] == (
        "注意：已达到 ￥${threshold}"
    )
    assert _typed_metadata(cast(object, updated.metadata))["key_budget_notice_period"] is None

    with pytest.raises(ValidationError):
        NewTeamRequest(metadata={"key_budget_notice_period": "weekly"})
    with pytest.raises(ValidationError):
        NewTeamRequest(metadata={"key_budget_notice_prefix_template": "没有金额占位符"})


def test_team_patch_keeps_null_so_rfc7386_can_remove_the_thresholds() -> None:
    request: Final = PatchTeamRequest(metadata={"key_budget_notice_thresholds": None})
    metadata: Final[object] = cast(object, request.metadata)  # pyright: ignore[reportUnknownMemberType]  # legacy untyped metadata field

    assert _typed_metadata(metadata) == {"key_budget_notice_thresholds": None}
