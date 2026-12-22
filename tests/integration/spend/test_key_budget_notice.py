import uuid
from typing import Final
from urllib.parse import unquote

import httpx
import pytest
from integration._support.client import Gateway, eventually


def _chat(gateway: Gateway, model: str, key: str, label: str) -> httpx.Response:
    return gateway.request(
        "POST",
        "/v1/chat/completions",
        {
            "model": model,
            "max_tokens": 20,
            "messages": [{"role": "user", "content": f"{label} {uuid.uuid4().hex}"}],
        },
        key=key,
    )


def test_key_budget_notice_interrupts_once_for_personal_and_team_keys(gateway: Gateway) -> None:
    with gateway.scenario() as scenario:
        model: Final = scenario.model(input_cost_per_token=0.001, output_cost_per_token=0.002)
        personal_key: Final = scenario.key(
            models=[model],
            budget_notice_thresholds=[{"amount": 0.05, "content": "请关注余额"}],
        )
        team_id: Final = scenario.team()
        team_key: Final = scenario.key(team_id=team_id, models=[model])

        first_personal: Final = _chat(gateway, model, personal_key, "personal")
        assert first_personal.status_code == 200, first_personal.text
        assert "x-litellm-budget-notice" not in first_personal.headers

        personal_notice = eventually(
            lambda: _chat(gateway, model, personal_key, "personal"),
            lambda response: response.status_code == 400,
            seconds=30,
        )
        assert personal_notice.json() == {
            "error": {
                "message": "当前 Key 已达到 ￥0.05 金额档位，请关注余额",
                "type": "budget_notice",
                "param": None,
                "code": "notice",
            }
        }
        assert personal_notice.headers["x-should-retry"] == "false"
        assert personal_notice.headers["x-litellm-budget-notice"] == "0.05"
        assert personal_notice.headers["x-litellm-budget-notice-source"] == "key"
        assert personal_notice.headers["x-litellm-budget-notice-code"] == "notice"
        personal_content: Final = personal_notice.headers["x-litellm-budget-notice-content"]
        assert personal_content.isascii()
        assert unquote(personal_content) == "请关注余额"
        assert float(personal_notice.headers["x-litellm-budget-notice-spend"]) >= 0.05

        repeated_personal: Final = _chat(gateway, model, personal_key, "personal")
        assert repeated_personal.status_code == 200, repeated_personal.text
        assert "x-litellm-budget-notice" not in repeated_personal.headers

        first_team: Final = _chat(gateway, model, team_key, "team")
        assert first_team.status_code == 200, first_team.text
        assert "x-litellm-budget-notice" not in first_team.headers

        gateway.post(
            "/team/update",
            {
                "team_id": team_id,
                "metadata": {"key_budget_notice_thresholds": [{"amount": 0.05, "content": "请及时充值"}]},
            },
        )
        team_notice: Final = _chat(gateway, model, team_key, "team")
        assert team_notice.status_code == 400, team_notice.text
        assert team_notice.json()["error"] == {
            "message": "当前 Key 已达到 ￥0.05 金额档位，请及时充值",
            "type": "budget_notice",
            "param": None,
            "code": "notice",
        }
        assert team_notice.headers["x-litellm-budget-notice"] == "0.05"
        assert team_notice.headers["x-litellm-budget-notice-source"] == "team"
        assert team_notice.headers["x-litellm-budget-notice-code"] == "notice"
        team_content: Final = team_notice.headers["x-litellm-budget-notice-content"]
        assert team_content.isascii()
        assert unquote(team_content) == "请及时充值"

        repeated_team: Final = _chat(gateway, model, team_key, "team")
        assert repeated_team.status_code == 200, repeated_team.text
        assert "x-litellm-budget-notice" not in repeated_team.headers


@pytest.mark.parametrize("endpoint", ["/v1/responses", "/v1/messages"])
def test_model_client_retry_succeeds_after_the_budget_notice(gateway: Gateway, endpoint: str) -> None:
    with gateway.scenario() as scenario:
        model: Final = scenario.model(input_cost_per_token=0.001, output_cost_per_token=0.002)
        key: Final = scenario.key(
            models=[model],
            budget_notice_thresholds=[{"amount": 0.05, "content": "请及时充值"}],
        )

        def call(label: str) -> httpx.Response:
            prompt: Final = f"{endpoint} {label} {uuid.uuid4().hex}"
            if endpoint == "/v1/responses":
                body = {"model": model, "input": prompt}
            else:
                body = {"model": model, "max_tokens": 20, "messages": [{"role": "user", "content": prompt}]}
            return gateway.request("POST", endpoint, body, key=key)

        first: Final = call("baseline")
        assert first.status_code == 200, first.text

        interruption: Final = eventually(
            lambda: call("threshold"),
            lambda response: response.status_code == 400,
            seconds=30,
        )
        body: Final = interruption.json()
        error: Final = body["error"]
        assert error["message"] == "当前 Key 已达到 ￥0.05 金额档位，请及时充值"
        if endpoint == "/v1/messages":
            assert error["litellm_error_code"] == "notice"
        else:
            assert error["code"] == "notice"
        assert interruption.headers["x-should-retry"] == "false"

        retried: Final = call("retry")
        assert retried.status_code == 200, retried.text
        assert "x-litellm-budget-notice" not in retried.headers


def test_team_monthly_notice_tracks_each_member_key_window_and_retry_succeeds(gateway: Gateway) -> None:
    with gateway.scenario() as scenario:
        model: Final = scenario.model(input_cost_per_token=0.001, output_cost_per_token=0.002)
        team_id: Final = scenario.team(
            metadata={
                "key_budget_notice_prefix_template": "提醒：成员 Key 本月已达到 ￥${threshold}",
                "key_budget_notice_period": "monthly",
                "key_budget_notice_thresholds": [{"amount": 0.05, "content": "本月用量已到档位"}],
            }
        )
        key: Final = scenario.key(team_id=team_id, models=[model])

        interruption: Final = eventually(
            lambda: _chat(gateway, model, key, "team-monthly"),
            lambda response: response.status_code == 400,
            seconds=30,
        )
        assert interruption.json()["error"]["message"] == (
            "提醒：成员 Key 本月已达到 ￥0.05，本月用量已到档位"
        )
        assert interruption.headers["x-should-retry"] == "false"

        retried: Final = _chat(gateway, model, key, "team-monthly-retry")
        assert retried.status_code == 200, retried.text
