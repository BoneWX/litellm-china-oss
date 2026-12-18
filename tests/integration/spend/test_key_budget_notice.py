import uuid
from typing import Final
from urllib.parse import unquote

import httpx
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


def test_key_budget_notice_header_is_emitted_once_for_personal_and_team_keys(gateway: Gateway) -> None:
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
            lambda response: response.status_code == 200 and "x-litellm-budget-notice" in response.headers,
            seconds=30,
        )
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
        assert team_notice.status_code == 200, team_notice.text
        assert team_notice.headers["x-litellm-budget-notice"] == "0.05"
        assert team_notice.headers["x-litellm-budget-notice-source"] == "team"
        assert team_notice.headers["x-litellm-budget-notice-code"] == "notice"
        team_content: Final = team_notice.headers["x-litellm-budget-notice-content"]
        assert team_content.isascii()
        assert unquote(team_content) == "请及时充值"

        repeated_team: Final = _chat(gateway, model, team_key, "team")
        assert repeated_team.status_code == 200, repeated_team.text
        assert "x-litellm-budget-notice" not in repeated_team.headers
