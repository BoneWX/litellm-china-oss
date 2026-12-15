"""
Tests for POST /policy/templates/test endpoint logic.

Tests _test_guardrail_definitions and _compute_overall_action directly
without needing a running proxy.
"""

import json
from pathlib import Path
from typing import Final
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import Request

import litellm
from litellm.proxy._types import UserAPIKeyAuth
from litellm.proxy.management_endpoints.policy_endpoints.endpoints import (
    POLICY_TEMPLATES_GITHUB_URL,
    EnrichTemplateRequest,
    GuardrailTestResultEntry,
    SuggestTemplatesRequest,
    _compute_overall_action,
    _test_guardrail_definitions,
    _validate_enrichment_request,
    get_policy_templates,
    list_policies,
    suggest_policy_template_categories,
    suggest_policy_templates,
)
from litellm.proxy.policy_engine.policy_registry import get_policy_registry
from litellm.proxy.ui_crud_endpoints.proxy_setting_endpoints import (
    ALLOWED_UI_SETTINGS_FIELDS,
    SYNC_ONLINE_POLICY_TEMPLATES_UI_SETTING,
    UISettings,
)
from litellm.types.proxy.policy_engine import (
    PolicyGuardrailsResponse,
    PolicyListResponse,
    PolicyScopeResponse,
    PolicySummaryItem,
)
from litellm.types.proxy.policy_engine.template_types import (
    PolicyTemplateCategorySuggestion,
    SuggestTemplateCategoriesRequest,
)


@pytest.mark.asyncio
async def test_pattern_based_guardrail_masks_pii():
    """A pattern-based guardrail should mask matching PII."""
    guardrail_defs = [
        {
            "guardrail_name": "test-ssn-masker",
            "litellm_params": {
                "guardrail": "litellm_content_filter",
                "mode": "pre_call",
                "patterns": [
                    {
                        "pattern_type": "prebuilt",
                        "pattern_name": "us_ssn",
                        "action": "MASK",
                    }
                ],
                "pattern_redaction_format": "[{pattern_name}_REDACTED]",
            },
            "guardrail_info": {"description": "Masks US SSNs"},
        }
    ]

    results = await _test_guardrail_definitions(
        guardrail_definitions=guardrail_defs,
        text="My SSN is 123-45-6789",
    )

    assert len(results) == 1
    assert results[0]["guardrail_name"] == "test-ssn-masker"
    assert results[0]["action"] == "masked"
    assert "123-45-6789" not in results[0]["output_text"]
    assert "REDACTED" in results[0]["output_text"]


@pytest.mark.asyncio
async def test_blocked_words_guardrail_blocks():
    """A blocked_words guardrail should block matching text."""
    guardrail_defs = [
        {
            "guardrail_name": "test-word-blocker",
            "litellm_params": {
                "guardrail": "litellm_content_filter",
                "mode": "pre_call",
                "blocked_words": [
                    {
                        "keyword": "forbidden_word",
                        "action": "BLOCK",
                        "description": "test block",
                    }
                ],
            },
            "guardrail_info": {"description": "Blocks forbidden words"},
        }
    ]

    results = await _test_guardrail_definitions(
        guardrail_definitions=guardrail_defs,
        text="This contains forbidden_word in it",
    )

    assert len(results) == 1
    assert results[0]["guardrail_name"] == "test-word-blocker"
    assert results[0]["action"] == "blocked"


@pytest.mark.asyncio
async def test_clean_text_passes():
    """Clean text should pass all guardrails."""
    guardrail_defs = [
        {
            "guardrail_name": "test-ssn-masker",
            "litellm_params": {
                "guardrail": "litellm_content_filter",
                "mode": "pre_call",
                "patterns": [
                    {
                        "pattern_type": "prebuilt",
                        "pattern_name": "us_ssn",
                        "action": "MASK",
                    }
                ],
            },
            "guardrail_info": {"description": "Masks US SSNs"},
        }
    ]

    results = await _test_guardrail_definitions(
        guardrail_definitions=guardrail_defs,
        text="Hello, this is a perfectly clean message.",
    )

    assert len(results) == 1
    assert results[0]["action"] == "passed"
    assert results[0]["output_text"] == "Hello, this is a perfectly clean message."


@pytest.mark.asyncio
async def test_unsupported_guardrail_type():
    """Non-litellm_content_filter types should return unsupported."""
    guardrail_defs = [
        {
            "guardrail_name": "test-mcp",
            "litellm_params": {
                "guardrail": "mcp_security",
                "mode": "pre_call",
            },
            "guardrail_info": {"description": "MCP guardrail"},
        }
    ]

    results = await _test_guardrail_definitions(
        guardrail_definitions=guardrail_defs,
        text="Any text",
    )

    assert len(results) == 1
    assert results[0]["action"] == "unsupported"
    assert "mcp_security" in results[0]["details"]


@pytest.mark.asyncio
async def test_multiple_guardrails_mixed_results():
    """Multiple guardrails with different outcomes."""
    guardrail_defs = [
        {
            "guardrail_name": "ssn-masker",
            "litellm_params": {
                "guardrail": "litellm_content_filter",
                "mode": "pre_call",
                "patterns": [
                    {
                        "pattern_type": "prebuilt",
                        "pattern_name": "us_ssn",
                        "action": "MASK",
                    }
                ],
                "pattern_redaction_format": "[{pattern_name}_REDACTED]",
            },
            "guardrail_info": {"description": "Masks SSNs"},
        },
        {
            "guardrail_name": "email-masker",
            "litellm_params": {
                "guardrail": "litellm_content_filter",
                "mode": "pre_call",
                "patterns": [
                    {
                        "pattern_type": "prebuilt",
                        "pattern_name": "email",
                        "action": "MASK",
                    }
                ],
                "pattern_redaction_format": "[{pattern_name}_REDACTED]",
            },
            "guardrail_info": {"description": "Masks emails"},
        },
    ]

    results = await _test_guardrail_definitions(
        guardrail_definitions=guardrail_defs,
        text="My SSN is 123-45-6789 but no email here",
    )

    assert len(results) == 2
    ssn_result = next(r for r in results if r["guardrail_name"] == "ssn-masker")
    email_result = next(r for r in results if r["guardrail_name"] == "email-masker")
    assert ssn_result["action"] == "masked"
    assert email_result["action"] == "passed"


def test_compute_overall_action_blocked_wins():
    results: list[GuardrailTestResultEntry] = [
        GuardrailTestResultEntry(
            guardrail_name="a", action="passed", output_text="", details=""
        ),
        GuardrailTestResultEntry(
            guardrail_name="b", action="blocked", output_text="", details=""
        ),
        GuardrailTestResultEntry(
            guardrail_name="c", action="masked", output_text="", details=""
        ),
    ]
    assert _compute_overall_action(results) == "blocked"


def test_compute_overall_action_masked_wins_over_passed():
    results: list[GuardrailTestResultEntry] = [
        GuardrailTestResultEntry(
            guardrail_name="a", action="passed", output_text="", details=""
        ),
        GuardrailTestResultEntry(
            guardrail_name="b", action="masked", output_text="", details=""
        ),
    ]
    assert _compute_overall_action(results) == "masked"


def test_compute_overall_action_all_passed():
    results: list[GuardrailTestResultEntry] = [
        GuardrailTestResultEntry(
            guardrail_name="a", action="passed", output_text="", details=""
        ),
        GuardrailTestResultEntry(
            guardrail_name="b", action="passed", output_text="", details=""
        ),
    ]
    assert _compute_overall_action(results) == "passed"


def test_compute_overall_action_empty():
    assert _compute_overall_action([]) == "passed"


class TestEnrichPolicyTemplateStreamKeepalive:
    async def _collect_endpoint_body(self, monkeypatch, interval, delay=0.3) -> tuple[list[bytes], dict]:
        import asyncio
        from unittest.mock import MagicMock

        import litellm
        import litellm.proxy.management_endpoints.policy_endpoints.endpoints as policy_endpoints
        import litellm.proxy.proxy_server as proxy_server
        from fastapi.responses import StreamingResponse
        from litellm.proxy._types import LitellmUserRoles, UserAPIKeyAuth
        from litellm.proxy.management_endpoints.policy_endpoints.endpoints import (
            EnrichTemplateRequest,
            enrich_policy_template_stream,
        )

        monkeypatch.setattr(litellm, "sse_keepalive_ping_interval_seconds", interval)

        async def _name_chunks():
            await asyncio.sleep(delay)
            chunk = MagicMock()
            chunk.choices = [MagicMock()]
            chunk.choices[0].delta.content = "Rival Air\n"
            yield chunk

        class SlowRouter:
            async def acompletion(self, **kwargs):
                return _name_chunks()

        async def _no_variations(competitors, model):
            return {}

        monkeypatch.setattr(proxy_server, "llm_router", SlowRouter())
        monkeypatch.setattr(policy_endpoints, "_generate_competitor_variations", _no_variations)

        response = await enrich_policy_template_stream(
            data=EnrichTemplateRequest(
                template_id="competitor-mention-detection",
                parameters={"brand_name": "Acme"},
                model="gpt-5.4-mini",
            ),
            request=MagicMock(),
            user_api_key_dict=UserAPIKeyAuth(user_id="admin", user_role=LitellmUserRoles.PROXY_ADMIN),
        )
        assert isinstance(response, StreamingResponse)
        chunks = [chunk if isinstance(chunk, bytes) else chunk.encode() async for chunk in response.body_iterator]
        return chunks, dict(response.headers)

    @pytest.mark.asyncio
    async def test_endpoint_pings_while_competitor_discovery_is_still_running(self, monkeypatch):
        chunks, headers = await self._collect_endpoint_body(monkeypatch, interval=0.05)

        assert headers["content-type"].startswith("text/event-stream")
        assert headers["cache-control"] == "no-cache"
        assert headers["x-accel-buffering"] == "no"
        assert chunks[0] == b": ping\n\n"
        assert chunks.count(b": ping\n\n") >= 3
        assert b'data: {"type": "competitor", "name": "Rival Air"}\n\n' in chunks
        assert chunks[-1].startswith(b'data: {"type": "done"')

    @pytest.mark.asyncio
    async def test_endpoint_stream_is_untouched_while_keepalives_are_unconfigured(self, monkeypatch):
        chunks, _ = await self._collect_endpoint_body(monkeypatch, interval=None, delay=0.15)

        assert b": ping\n\n" not in chunks
        assert chunks[0] == b'data: {"type": "competitor", "name": "Rival Air"}\n\n'
        assert chunks[-1].startswith(b'data: {"type": "done"')


def _policy_list_request() -> Request:
    return Request({"type": "http", "method": "GET", "path": "/policy/list", "headers": []})


def _summary_item(inherit, resolved_guardrails, inheritance_chain) -> PolicySummaryItem:
    return PolicySummaryItem(
        inherit=inherit,
        scope=PolicyScopeResponse(),
        guardrails=PolicyGuardrailsResponse(),
        resolved_guardrails=resolved_guardrails,
        inheritance_chain=inheritance_chain,
    )


@pytest.fixture
def policy_registry():
    registry = get_policy_registry()
    registry.clear()
    yield registry
    registry.clear()


@pytest.mark.asyncio
async def test_list_policies_is_empty_before_any_policy_is_loaded(policy_registry):
    response = await list_policies(request=_policy_list_request(), user_api_key_dict=UserAPIKeyAuth())

    assert response == PolicyListResponse(policies={}, total_count=0)


@pytest.mark.parametrize(
    ("policies_config", "expected_policies"),
    [
        ({}, {}),
        (
            {"solo": {"description": "standalone", "guardrails": {"add": ["pii"]}}},
            {"solo": _summary_item(None, ["pii"], ["solo"])},
        ),
        (
            {
                "base": {"guardrails": {"add": ["pii"]}},
                "child": {"inherit": "base", "guardrails": {"add": ["audit"], "remove": ["pii"]}},
                "conditional": {"guardrails": {"add": ["toxicity"]}, "condition": {"model": "gpt-4.*"}},
                "empty": {"guardrails": {"remove": ["pii"]}},
            },
            {
                "base": _summary_item(None, ["pii"], ["base"]),
                "child": _summary_item("base", ["audit"], ["base", "child"]),
                "conditional": _summary_item(None, ["toxicity"], ["conditional"]),
                "empty": _summary_item(None, [], ["empty"]),
            },
        ),
    ],
)
@pytest.mark.asyncio
async def test_list_policies_reports_each_loaded_policy_with_its_resolved_guardrails(
    policy_registry, policies_config, expected_policies
):
    policy_registry.load_policies(policies_config)

    response = await list_policies(request=_policy_list_request(), user_api_key_dict=UserAPIKeyAuth())

    assert response == PolicyListResponse(policies=expected_policies, total_count=0)
    assert list(response.policies) == list(expected_policies)


@pytest.mark.parametrize("flag", ["LITELLM_OFFLINE_MODE", "LITELLM_LOCAL_POLICY_TEMPLATES"])
@pytest.mark.asyncio
async def test_policy_templates_serve_the_bundled_copy_without_fetching(monkeypatch: pytest.MonkeyPatch, flag: str):
    monkeypatch.setenv(flag, "true")
    bundled = json.loads((Path(litellm.__file__).parent / "policy_templates_backup.json").read_text(encoding="utf-8"))

    with (
        patch(
            "litellm.llms.custom_httpx.http_handler.get_async_httpx_client",
            side_effect=AssertionError("policy templates were fetched"),
        ) as get_client,
        patch(
            "litellm.proxy.ui_crud_endpoints.proxy_setting_endpoints.resolve_effective_ui_settings",
            side_effect=AssertionError("UI settings were read for a hard-local template catalog"),
        ),
    ):
        response = await get_policy_templates(
            request=_policy_list_request(),
            policy_templates=None,
            user_api_key_dict=UserAPIKeyAuth(),
        )

    get_client.assert_not_called()
    assert response == [{**template, "source": "builtin", "editable": False} for template in bundled]


def test_bundled_policy_templates_are_the_curated_domestic_catalog():
    bundled = json.loads((Path(litellm.__file__).parent / "policy_templates_backup.json").read_text(encoding="utf-8"))

    assert [template["id"] for template in bundled] == [
        "baseline-pii-protection",
        "nsfw-content-filter-basic",
        "nsfw-content-filter-all-regions",
        "mcp-security-unregistered-server-block",
        "competitor-mention-detection",
    ]


def test_sync_online_policy_templates_is_an_admin_ui_setting():
    assert UISettings().sync_online_policy_templates is False
    assert UISettings(sync_online_policy_templates=True).sync_online_policy_templates is True
    assert SYNC_ONLINE_POLICY_TEMPLATES_UI_SETTING in ALLOWED_UI_SETTINGS_FIELDS


def _effective_ui_settings(values: dict[str, object]) -> MagicMock:
    response = MagicMock()
    response.values = values
    return response


@pytest.mark.asyncio
async def test_policy_templates_stay_local_when_online_sync_is_disabled(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.delenv("LITELLM_OFFLINE_MODE", raising=False)
    monkeypatch.delenv("LITELLM_LOCAL_POLICY_TEMPLATES", raising=False)

    with (
        patch(
            "litellm.proxy.ui_crud_endpoints.proxy_setting_endpoints.resolve_effective_ui_settings",
            AsyncMock(return_value=_effective_ui_settings({})),
        ),
        patch(
            "litellm.llms.custom_httpx.http_handler.get_async_httpx_client",
            side_effect=AssertionError("online templates fetched while the UI setting was disabled"),
        ),
    ):
        response = await get_policy_templates(
            request=_policy_list_request(),
            policy_templates=None,
            user_api_key_dict=UserAPIKeyAuth(),
        )

    assert {template["id"] for template in response} == {
        "baseline-pii-protection",
        "nsfw-content-filter-basic",
        "nsfw-content-filter-all-regions",
        "mcp-security-unregistered-server-block",
        "competitor-mention-detection",
    }


@pytest.mark.asyncio
async def test_policy_templates_fetch_online_catalog_when_ui_setting_is_enabled(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.delenv("LITELLM_OFFLINE_MODE", raising=False)
    monkeypatch.delenv("LITELLM_LOCAL_POLICY_TEMPLATES", raising=False)
    online_templates = [{"id": "online-policy", "title": "Online Policy"}]
    response = MagicMock(status_code=200)
    response.json.return_value = online_templates
    client = MagicMock()
    client.get = AsyncMock(return_value=response)

    with (
        patch(
            "litellm.proxy.ui_crud_endpoints.proxy_setting_endpoints.resolve_effective_ui_settings",
            AsyncMock(return_value=_effective_ui_settings({SYNC_ONLINE_POLICY_TEMPLATES_UI_SETTING: True})),
        ),
        patch(
            "litellm.llms.custom_httpx.http_handler.get_async_httpx_client",
            return_value=client,
        ),
    ):
        templates = await get_policy_templates(
            request=_policy_list_request(),
            policy_templates=None,
            user_api_key_dict=UserAPIKeyAuth(),
        )

    client.get.assert_awaited_once_with(POLICY_TEMPLATES_GITHUB_URL)
    assert templates == [{**template, "source": "builtin", "editable": False} for template in online_templates]


@pytest.mark.asyncio
async def test_policy_templates_use_config_override_without_database(monkeypatch: pytest.MonkeyPatch):
    from litellm.proxy import proxy_server
    from litellm.proxy.config_resolvers import SettingsStore

    monkeypatch.delenv("LITELLM_OFFLINE_MODE", raising=False)
    monkeypatch.delenv("LITELLM_LOCAL_POLICY_TEMPLATES", raising=False)
    monkeypatch.setattr(proxy_server, "prisma_client", None)
    settings: Final = SettingsStore("general_settings")
    settings.load_yaml({SYNC_ONLINE_POLICY_TEMPLATES_UI_SETTING: True})
    monkeypatch.setattr(proxy_server.proxy_config, "settings", settings)
    online_templates = [{"id": "online-policy", "title": "Online Policy"}]
    response = MagicMock(status_code=200)
    response.json.return_value = online_templates
    client = MagicMock()
    client.get = AsyncMock(return_value=response)

    with patch(
        "litellm.llms.custom_httpx.http_handler.get_async_httpx_client",
        return_value=client,
    ):
        templates = await get_policy_templates(
            request=_policy_list_request(),
            policy_templates=None,
            user_api_key_dict=UserAPIKeyAuth(),
        )

    assert templates == [{**template, "source": "builtin", "editable": False} for template in online_templates]


@pytest.mark.asyncio
async def test_policy_templates_fall_back_to_curated_catalog_when_online_fetch_fails(
    monkeypatch: pytest.MonkeyPatch,
):
    monkeypatch.delenv("LITELLM_OFFLINE_MODE", raising=False)
    monkeypatch.delenv("LITELLM_LOCAL_POLICY_TEMPLATES", raising=False)
    client = MagicMock()
    client.get = AsyncMock(side_effect=RuntimeError("network unavailable"))

    with (
        patch(
            "litellm.proxy.ui_crud_endpoints.proxy_setting_endpoints.resolve_effective_ui_settings",
            AsyncMock(return_value=_effective_ui_settings({SYNC_ONLINE_POLICY_TEMPLATES_UI_SETTING: True})),
        ),
        patch(
            "litellm.llms.custom_httpx.http_handler.get_async_httpx_client",
            return_value=client,
        ),
    ):
        templates = await get_policy_templates(
            request=_policy_list_request(),
            policy_templates=None,
            user_api_key_dict=UserAPIKeyAuth(),
        )

    assert len(templates) == 5
    assert all(template["id"] != "online-policy" for template in templates)


@pytest.mark.asyncio
async def test_ai_template_suggestions_use_the_same_effective_catalog():
    effective_templates = [{"id": "custom-template", "title": "Custom Template"}]
    suggestion = {"selected_templates": [{"template_id": "custom-template", "reason": "matches"}], "explanation": "ok"}

    with (
        patch(
            "litellm.proxy.management_endpoints.policy_endpoints.endpoints._load_effective_policy_templates",
            AsyncMock(return_value=effective_templates),
        ),
        patch(
            "litellm.proxy.management_endpoints.policy_endpoints.ai_policy_suggester.AiPolicySuggester.suggest",
            AsyncMock(return_value=suggestion),
        ) as suggest,
    ):
        result = await suggest_policy_templates(
            data=SuggestTemplatesRequest(description="block personal identifiers"),
            request=_policy_list_request(),
            policy_templates=None,
            user_api_key_dict=UserAPIKeyAuth(),
        )

    assert result == suggestion
    assert suggest.await_args is not None
    assert suggest.await_args.kwargs["templates"] == [
        {**effective_templates[0], "source": "builtin", "editable": False}
    ]


@pytest.mark.asyncio
async def test_template_category_suggestions_use_effective_catalog_categories():
    catalog = [
        {"id": "builtin-template", "title": "Builtin", "tags": ["PII Protection", "Security"]},
        {"id": "custom:template-1", "title": "Custom", "tags": ["Security", "行业合规"]},
    ]
    suggestion = PolicyTemplateCategorySuggestion(
        categories=("Security", "行业合规"),
        reused_categories=("Security", "行业合规"),
        new_categories=(),
        reason="Matches the existing security and compliance categories",
    )

    with (
        patch(
            "litellm.proxy.management_endpoints.policy_endpoints.endpoints._load_policy_template_catalog",
            AsyncMock(return_value=catalog),
        ),
        patch(
            "litellm.proxy.management_endpoints.policy_endpoints.ai_policy_category_suggester.AiPolicyCategorySuggester.suggest",
            AsyncMock(return_value=suggestion),
        ) as suggest,
    ):
        result = await suggest_policy_template_categories(
            data=SuggestTemplateCategoriesRequest(
                template_name="行业安全策略",
                description="Block internal data leakage",
                example_sentences=("secret internal document",),
                guardrails=("pii_masker",),
                model="gpt-5.1",
            ),
            request=_policy_list_request(),
            policy_templates=None,
            user_api_key_dict=UserAPIKeyAuth(),
        )

    assert result == suggestion
    assert suggest.await_args is not None
    assert suggest.await_args.kwargs == {
        "template_name": "行业安全策略",
        "description": "Block internal data leakage",
        "example_sentences": ("secret internal document",),
        "guardrails": ("pii_masker",),
        "existing_categories": ("PII Protection", "Security", "行业合规"),
        "model": "gpt-5.1",
    }


@pytest.mark.asyncio
async def test_template_enrichment_uses_the_same_effective_catalog():
    online_template = {
        "id": "online-brand-template",
        "llm_enrichment": {
            "parameter": "brand_name",
            "prompt": "Find competitors of {{brand_name}}",
            "result_key": "competitors",
        },
    }

    with patch(
        "litellm.proxy.management_endpoints.policy_endpoints.endpoints._load_effective_policy_templates",
        AsyncMock(return_value=[online_template]),
    ):
        template, enrichment, brand_name = await _validate_enrichment_request(
            EnrichTemplateRequest(
                template_id="online-brand-template",
                parameters={"brand_name": "Example Air"},
            )
        )

    assert template == online_template
    assert enrichment == online_template["llm_enrichment"]
    assert brand_name == "Example Air"
