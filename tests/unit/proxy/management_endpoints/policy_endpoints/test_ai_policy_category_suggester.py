import json
from types import SimpleNamespace
from typing import Final, cast
from unittest.mock import AsyncMock

import pytest

import litellm
from litellm.constants import DEFAULT_COMPETITOR_DISCOVERY_MODEL
from litellm.proxy import proxy_server
from litellm.proxy._types import ProxyException
from litellm.proxy.management_endpoints.policy_endpoints.ai_policy_category_suggester import (
    AiPolicyCategorySuggester,
)
from litellm.types.utils import ChatCompletionMessageToolCall, Function


def _tool_response(arguments: dict[str, object]) -> SimpleNamespace:
    tool_call: Final = ChatCompletionMessageToolCall(
        function=Function(
            arguments=json.dumps(arguments),
            name="suggest_template_categories",
        )
    )
    message: Final = SimpleNamespace(tool_calls=[tool_call])
    return SimpleNamespace(choices=[SimpleNamespace(message=message)])


@pytest.mark.asyncio
async def test_suggest_reuses_existing_categories_and_limits_new_categories(monkeypatch: pytest.MonkeyPatch) -> None:
    completion: Final = AsyncMock(
        return_value=_tool_response(
            {
                "categories": ["pii protection", "内容合规", "内容合规", "Security", "Extra"],
                "reason": "Matches privacy and compliance requirements",
            }
        )
    )
    monkeypatch.setattr(proxy_server, "llm_router", SimpleNamespace(acompletion=completion))

    suggestion: Final = await AiPolicyCategorySuggester().suggest(
        template_name="国内 PII 防护",
        description="保护身份证号、手机号和银行卡号",
        example_sentences=("我的身份证号是 110101199001011234",),
        guardrails=("pii_masker", "custom_filter"),
        existing_categories=("PII Protection", "Content Safety", "Security"),
        model="gpt-5.1",
    )

    assert suggestion.categories == ("PII Protection", "内容合规", "Security")
    assert suggestion.reused_categories == ("PII Protection", "Security")
    assert suggestion.new_categories == ("内容合规",)
    assert suggestion.reason == "Matches privacy and compliance requirements"

    await_args: Final = completion.await_args
    assert await_args is not None
    assert await_args.kwargs["model"] == "gpt-5.1"
    assert await_args.kwargs["tools"][0]["function"]["name"] == "suggest_template_categories"
    messages: Final = cast(  # cast-ok: completion receives the prompt messages assembled by the suggester
        list[dict[str, str]],
        await_args.kwargs["messages"],
    )
    assert "PII Protection" in messages[0]["content"]
    assert "国内 PII 防护" in messages[1]["content"]
    assert "身份证号" in messages[1]["content"]
    assert "pii_masker" in messages[1]["content"]


@pytest.mark.asyncio
async def test_suggest_falls_back_to_litellm_completion_with_default_model(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    completion: Final = AsyncMock(
        return_value=_tool_response(
            {
                "categories": ["Security"],
                "reason": "Fits the existing security category",
            }
        )
    )
    monkeypatch.setattr(proxy_server, "llm_router", None)
    monkeypatch.setattr(litellm, "acompletion", completion)

    suggestion: Final = await AiPolicyCategorySuggester().suggest(
        template_name="工具调用安全检查",
        description=None,
        example_sentences=(),
        guardrails=(),
        existing_categories=("Security",),
    )

    assert suggestion.categories == ("Security",)
    assert suggestion.reused_categories == ("Security",)
    assert suggestion.new_categories == ()
    await_args: Final = completion.await_args
    assert await_args is not None
    assert await_args.kwargs["model"] == DEFAULT_COMPETITOR_DISCOVERY_MODEL


@pytest.mark.parametrize(
    "response",
    [
        SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(tool_calls=None))]),
        SimpleNamespace(
            choices=[
                SimpleNamespace(
                    message=SimpleNamespace(
                        tool_calls=[
                            ChatCompletionMessageToolCall(
                                function=Function(arguments="not-json", name="suggest_template_categories")
                            )
                        ]
                    )
                )
            ]
        ),
        _tool_response({"categories": [], "reason": "no match"}),
    ],
)
@pytest.mark.asyncio
async def test_suggest_rejects_invalid_model_responses(
    monkeypatch: pytest.MonkeyPatch,
    response: SimpleNamespace,
) -> None:
    completion: Final = AsyncMock(return_value=response)
    monkeypatch.setattr(proxy_server, "llm_router", SimpleNamespace(acompletion=completion))

    with pytest.raises(ProxyException) as error:
        await AiPolicyCategorySuggester().suggest(
            template_name="国内 PII 防护",
            description="保护个人身份信息",
            example_sentences=(),
            guardrails=(),
            existing_categories=("PII Protection",),
            model="gpt-5.1",
        )

    assert error.value.code == "502"


@pytest.mark.asyncio
async def test_suggest_wraps_model_errors(monkeypatch: pytest.MonkeyPatch) -> None:
    completion: Final = AsyncMock(side_effect=RuntimeError("provider unavailable"))
    monkeypatch.setattr(proxy_server, "llm_router", SimpleNamespace(acompletion=completion))

    with pytest.raises(ProxyException, match="provider unavailable") as error:
        await AiPolicyCategorySuggester().suggest(
            template_name="国内 PII 防护",
            description="保护个人身份信息",
            example_sentences=(),
            guardrails=(),
            existing_categories=("PII Protection",),
            model="gpt-5.1",
        )

    assert error.value.code == "502"
    assert error.value.param == "model"
