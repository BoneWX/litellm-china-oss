from datetime import datetime, timezone
from itertools import count
from typing import Final, cast

import pytest
from pydantic import TypeAdapter, ValidationError

from litellm.proxy._types import NewTeamRequest, PatchTeamRequest, UpdateKeyRequest, UpdateTeamRequest, UserAPIKeyAuth
from litellm.proxy.spend_tracking.budget_notices import (
    budget_notice_client_for_route,
    budget_notice_headers,
    claim_budget_notice,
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

    headers: Final = budget_notice_headers(valid_token)

    assert headers["x-litellm-budget-notice-code"] == "notice"
    assert "x-litellm-budget-notice-content" not in headers


@pytest.mark.parametrize(
    ("route_type", "expected"),
    [
        ("acompletion", "codex"),
        ("aresponses", "codex"),
        ("aget_responses", "codex"),
        ("anthropic_messages", "anthropic"),
        ("atext_completion", None),
        ("aembedding", None),
    ],
)
def test_budget_notice_client_for_route(route_type: str, expected: str | None) -> None:
    assert budget_notice_client_for_route(route_type) == expected


def test_codex_native_warning_headers_use_budget_window_and_reset() -> None:
    reset_at: Final = datetime(2027, 1, 20, tzinfo=timezone.utc)
    valid_token: Final = UserAPIKeyAuth(
        token="codex-native-warning-test",
        spend=327.45,
        budget_duration="30d",
        budget_reset_at=reset_at,
    )
    valid_token.budget_notice_candidate = BudgetNoticeCandidate(
        spend=327.45,
        thresholds=(_tier(100), _tier(300)),
        source="key",
    )

    headers: Final = budget_notice_headers(valid_token, client="codex")

    assert headers["x-codex-primary-used-percent"] == "95"
    assert headers["x-codex-primary-window-minutes"] == "43200"
    assert headers["x-codex-primary-reset-at"] == str(int(reset_at.timestamp()))
    assert headers["x-codex-limit-name"] == "LiteLLM CNY 300 budget"
    assert headers["x-litellm-budget-notice"] == "300"

    next_request: Final = valid_token.model_copy(
        update={
            "budget_notice_candidate": valid_token.budget_notice_candidate,
            "budget_notice": None,
            "budget_notice_resolved": False,
        }
    )
    repeated: Final = budget_notice_headers(next_request, client="codex")

    assert repeated["x-codex-primary-used-percent"] == "95"
    assert "x-litellm-budget-notice" not in repeated


@pytest.mark.parametrize(
    ("budget_duration", "period"),
    [("1d", "daily"), ("7d", "weekly"), ("30d", "monthly")],
)
def test_anthropic_native_warning_headers_match_gateway_spend_cap_shape(
    budget_duration: str,
    period: str,
) -> None:
    reset_at: Final = datetime(2027, 1, 20, tzinfo=timezone.utc)
    valid_token: Final = UserAPIKeyAuth(
        token=f"anthropic-native-warning-test-{budget_duration}",
        spend=327.45,
        budget_duration=budget_duration,
        budget_reset_at=reset_at,
    )
    valid_token.budget_notice_candidate = BudgetNoticeCandidate(
        spend=327.45,
        thresholds=(_tier(100), _tier(300)),
        source="team",
    )

    headers: Final = budget_notice_headers(valid_token, client="anthropic")

    reset_epoch: Final = str(int(reset_at.timestamp()))
    assert {
        "anthropic-ratelimit-unified-status": headers["anthropic-ratelimit-unified-status"],
        "anthropic-ratelimit-unified-representative-claim": headers["anthropic-ratelimit-unified-representative-claim"],
        "anthropic-ratelimit-unified-overage-status": headers["anthropic-ratelimit-unified-overage-status"],
        "anthropic-ratelimit-unified-overage-utilization": headers["anthropic-ratelimit-unified-overage-utilization"],
        "anthropic-ratelimit-unified-overage-surpassed-threshold": headers[
            "anthropic-ratelimit-unified-overage-surpassed-threshold"
        ],
        "anthropic-ratelimit-unified-overage-period": headers["anthropic-ratelimit-unified-overage-period"],
        "anthropic-ratelimit-unified-reset": headers["anthropic-ratelimit-unified-reset"],
        "anthropic-ratelimit-unified-overage-reset": headers["anthropic-ratelimit-unified-overage-reset"],
    } == {
        "anthropic-ratelimit-unified-status": "allowed_warning",
        "anthropic-ratelimit-unified-representative-claim": "overage",
        "anthropic-ratelimit-unified-overage-status": "allowed_warning",
        "anthropic-ratelimit-unified-overage-utilization": "0.95",
        "anthropic-ratelimit-unified-overage-surpassed-threshold": "0.95",
        "anthropic-ratelimit-unified-overage-period": period,
        "anthropic-ratelimit-unified-reset": reset_epoch,
        "anthropic-ratelimit-unified-overage-reset": reset_epoch,
    }


def test_anthropic_native_warning_uses_early_utilization_for_non_final_tier() -> None:
    valid_token: Final = UserAPIKeyAuth(token="anthropic-native-warning-early-test", spend=150.0)
    valid_token.budget_notice_candidate = BudgetNoticeCandidate(
        spend=150.0,
        thresholds=(_tier(100), _tier(300)),
        source="key",
    )

    headers: Final = budget_notice_headers(valid_token, client="anthropic")

    assert headers["anthropic-ratelimit-unified-overage-utilization"] == "0.82"
    assert headers["anthropic-ratelimit-unified-overage-surpassed-threshold"] == "0.75"
    assert "anthropic-ratelimit-unified-overage-reset" not in headers
    assert "anthropic-ratelimit-unified-overage-period" not in headers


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
