from itertools import count
from typing import Final, cast

import pytest
from pydantic import TypeAdapter, ValidationError

from litellm.proxy._types import NewTeamRequest, PatchTeamRequest, UpdateKeyRequest, UpdateTeamRequest, UserAPIKeyAuth
from litellm.proxy.spend_tracking.budget_notices import (
    budget_notice_headers,
    budget_notice_interruption,
    claim_budget_notice,
    format_budget_notice_message,
    prepare_budget_notice_candidate,
)
from litellm.types.proxy.budget_notice import (
    BudgetNotice,
    BudgetNoticeCandidate,
    BudgetNoticeThreshold,
    normalize_budget_notice_thresholds,
    read_budget_notice_thresholds,
    resolve_budget_notice_rule,
)

_TOKENS: Final = count()
_METADATA: Final = TypeAdapter(dict[str, object])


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
    valid_token = _token(
        metadata={
            "budget_notice_thresholds": [
                {"amount": 100, "content": "请关注余额"},
                {"amount": 300, "content": "请及时充值"},
            ]
        }
    )

    first_candidate = await prepare_budget_notice_candidate(valid_token, spend=350.0)
    first_notice: Final = claim_budget_notice(valid_token, first_candidate)
    next_candidate = await prepare_budget_notice_candidate(valid_token, spend=400.0)

    assert first_notice == BudgetNotice(
        threshold=300.0,
        spend=350.0,
        source="key",
        content="请及时充值",
    )
    assert claim_budget_notice(valid_token, next_candidate) is None


@pytest.mark.asyncio
async def test_claims_each_successive_tier_once() -> None:
    valid_token = _token(metadata={"budget_notice_thresholds": [100, 300]})

    first = claim_budget_notice(
        valid_token,
        await prepare_budget_notice_candidate(valid_token, spend=100.0),
    )
    second = claim_budget_notice(
        valid_token,
        await prepare_budget_notice_candidate(valid_token, spend=300.0),
    )

    assert first is not None and first.threshold == 100.0
    assert second is not None and second.threshold == 300.0


@pytest.mark.asyncio
async def test_spend_reset_rearms_thresholds() -> None:
    valid_token = _token(metadata={"budget_notice_thresholds": [100]})
    initial: Final = claim_budget_notice(
        valid_token,
        await prepare_budget_notice_candidate(valid_token, spend=150.0),
    )
    after_reset_candidate = await prepare_budget_notice_candidate(valid_token, spend=50.0)
    claim_budget_notice(valid_token, after_reset_candidate)
    rearmed: Final = claim_budget_notice(
        valid_token,
        await prepare_budget_notice_candidate(valid_token, spend=100.0),
    )

    assert initial is not None and initial.threshold == 100.0
    assert rearmed is not None and rearmed.threshold == 100.0


@pytest.mark.asyncio
async def test_team_threshold_requires_key_inheritance_and_reports_source() -> None:
    valid_token = _token(
        team_id="team-1",
        team_metadata={"key_budget_notice_thresholds": [{"amount": 100, "content": "团队提醒"}]},
    )
    candidate = await prepare_budget_notice_candidate(valid_token, spend=100.0)
    notice = claim_budget_notice(valid_token, candidate)

    assert notice == BudgetNotice(threshold=100.0, spend=100.0, source="team", content="团队提醒")


@pytest.mark.asyncio
async def test_no_threshold_configuration_has_no_candidate_or_header() -> None:
    valid_token = _token(metadata={"inherit_team_budget_notice": False})

    assert await prepare_budget_notice_candidate(valid_token, spend=1_000_000.0) is None
    assert budget_notice_headers(valid_token) == {}


def test_headers_are_ascii_machine_readable_values() -> None:
    valid_token = _token()
    valid_token.budget_notice_candidate = BudgetNoticeCandidate(
        spend=327.45,
        thresholds=(_tier(100), _tier(300, "，请及时充值")),
        source="team",
    )
    assert budget_notice_interruption(valid_token, route_type="acompletion") is not None

    expected = {
        "x-litellm-budget-notice": "300",
        "x-litellm-budget-notice-spend": "327.45",
        "x-litellm-budget-notice-source": "team",
        "x-litellm-budget-notice-code": "notice",
        "x-litellm-budget-notice-content": "%EF%BC%8C%E8%AF%B7%E5%8F%8A%E6%97%B6%E5%85%85%E5%80%BC",
    }
    assert budget_notice_headers(valid_token) == expected
    assert budget_notice_headers(valid_token) == expected


def test_headers_omit_content_when_the_tier_has_no_extra_message() -> None:
    valid_token = _token()
    valid_token.budget_notice_candidate = BudgetNoticeCandidate(
        spend=150.0,
        thresholds=(_tier(100),),
        source="key",
    )
    assert budget_notice_interruption(valid_token, route_type="acompletion") is not None

    headers: Final = budget_notice_headers(valid_token)

    assert headers["x-litellm-budget-notice-code"] == "notice"
    assert "x-litellm-budget-notice-content" not in headers


def test_building_headers_does_not_consume_an_unresolved_notice() -> None:
    valid_token = _token()
    valid_token.budget_notice_candidate = BudgetNoticeCandidate(
        spend=150.0,
        thresholds=(_tier(100),),
        source="key",
    )

    assert budget_notice_headers(valid_token) == {}
    assert valid_token.budget_notice_resolved is False
    assert budget_notice_interruption(valid_token, route_type="acompletion") is not None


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

    assert budget_notice_interruption(valid_token, route_type=route_type) is None
    assert valid_token.budget_notice_resolved is False
    assert budget_notice_interruption(valid_token, route_type="acompletion") is not None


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

    interruption = budget_notice_interruption(valid_token, route_type="acompletion")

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

    assert budget_notice_interruption(valid_token, route_type="acompletion") is None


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

    interruption = budget_notice_interruption(valid_token, route_type=route_type)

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

    interruption = budget_notice_interruption(valid_token, route_type="acompletion")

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


def test_team_patch_keeps_null_so_rfc7386_can_remove_the_thresholds() -> None:
    request: Final = PatchTeamRequest(metadata={"key_budget_notice_thresholds": None})
    metadata: Final[object] = cast(object, request.metadata)  # pyright: ignore[reportUnknownMemberType]  # legacy untyped metadata field

    assert _typed_metadata(metadata) == {"key_budget_notice_thresholds": None}
