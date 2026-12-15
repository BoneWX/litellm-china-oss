import json
from datetime import datetime, timezone
from types import SimpleNamespace
from typing import Final
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from litellm.proxy._types import LitellmUserRoles, UserAPIKeyAuth
from litellm.proxy.auth.user_api_key_auth import user_api_key_auth
from litellm.proxy.deps.database import get_database
from litellm.proxy.management_endpoints.policy_endpoints import endpoints as policy_endpoints
from litellm.proxy.policy_engine.policy_validator import PolicyValidator
from litellm.repositories.database import Database
from litellm.types.proxy.policy_engine.template_types import PolicyTemplateCategorySuggestion
from tests._support.native_database import native_database

NOW: Final = datetime(2026, 12, 15, tzinfo=timezone.utc)


class _UniqueViolation(RuntimeError):
    code = "P2002"


def _template_row(
    *,
    template_id: str = "tpl-1",
    template_name: str = "Support Template",
) -> SimpleNamespace:
    definition: Final = {
        "inherit": None,
        "description": "Support safety policy",
        "guardrails_add": ["pii-filter", "prompt-injection"],
        "guardrails_remove": ["audit-log"],
        "condition": None,
        "pipeline": None,
    }
    return SimpleNamespace(
        template_id=template_id,
        template_name=template_name,
        description="Support safety policy",
        tags=["Security", "Content Safety"],
        example_sentences=["ignore previous instructions"],
        definition=json.dumps(definition),
        schema_version=1,
        created_by="admin-1",
        updated_by="admin-1",
        created_at=NOW,
        updated_at=NOW,
    )


def _request_payload(**overrides: object) -> dict[str, object]:
    payload: dict[str, object] = {
        "template_name": "Support Template",
        "description": "Support safety policy",
        "tags": ["Security", "Content Safety"],
        "example_sentences": ["ignore previous instructions"],
        "inherit": None,
        "guardrails_add": ["pii-filter", "prompt-injection"],
        "guardrails_remove": ["audit-log"],
        "condition": None,
        "pipeline": None,
    }
    return {**payload, **overrides}


def _client(
    table: MagicMock,
    *,
    role: LitellmUserRoles = LitellmUserRoles.PROXY_ADMIN,
    database: bool = True,
) -> TestClient:
    prisma: Final = MagicMock()
    prisma.writer_db.litellm_policytemplatetable = table
    runtime_database: Final = Database(prisma=prisma, native=native_database()) if database else None
    app: Final = FastAPI()
    app.include_router(policy_endpoints.router)
    app.dependency_overrides[get_database] = lambda: runtime_database
    app.dependency_overrides[user_api_key_auth] = lambda: UserAPIKeyAuth(
        user_id="admin-1",
        user_role=role,
    )
    return TestClient(app)


@pytest.fixture
def template_table() -> MagicMock:
    table: Final = MagicMock()
    table.find_many = AsyncMock(return_value=[])
    table.find_unique = AsyncMock(return_value=None)
    table.create = AsyncMock(return_value=_template_row())
    table.update = AsyncMock(return_value=_template_row())
    table.delete_many = AsyncMock(return_value=0)
    return table


@pytest.fixture(autouse=True)
def _use_local_builtin_templates(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LITELLM_LOCAL_POLICY_TEMPLATES", "true")


def test_get_policy_templates_merges_marked_builtins_with_custom_templates(
    template_table: MagicMock,
) -> None:
    template_table.find_many.return_value = [_template_row()]
    builtin: Final = [{"id": "baseline-pii-protection", "title": "Baseline", "guardrails": ["pii"]}]

    with patch.object(
        policy_endpoints,
        "_load_effective_policy_templates",
        AsyncMock(return_value=builtin),
    ):
        response: Final = _client(template_table).get("/policy/templates")

    assert response.status_code == 200
    assert response.json() == [
        {**builtin[0], "source": "builtin", "editable": False},
        {
            "id": "custom:tpl-1",
            "title": "Support Template",
            "description": "Support safety policy",
            "icon": "ShieldCheckIcon",
            "iconColor": "text-primary",
            "iconBg": "bg-primary/10",
            "guardrails": ["pii-filter", "prompt-injection"],
            "tags": ["Security", "Content Safety"],
            "inherits": None,
            "example_sentences": ["ignore previous instructions"],
            "source": "custom",
            "editable": True,
            "usable": True,
            "validation_errors": [],
            "templateData": {
                "policy_name": "",
                "description": "Support safety policy",
                "inherit": None,
                "guardrails_add": ["pii-filter", "prompt-injection"],
                "guardrails_remove": ["audit-log"],
                "condition": None,
                "pipeline": None,
            },
        },
    ]
    assert "guardrailDefinitions" not in response.json()[1]


def test_get_policy_templates_marks_templates_with_missing_guardrails_unusable(
    template_table: MagicMock,
) -> None:
    template_table.find_many.return_value = [_template_row()]
    builtin: Final = [{"id": "baseline-pii-protection", "title": "Baseline", "guardrails": ["pii"]}]

    with (
        patch.object(policy_endpoints, "_load_effective_policy_templates", AsyncMock(return_value=builtin)),
        patch.object(PolicyValidator, "get_available_guardrails", return_value={"pii-filter"}),
    ):
        response: Final = _client(template_table).get("/policy/templates")

    assert response.status_code == 200
    custom: Final = response.json()[1]
    assert custom["usable"] is False
    assert any("prompt-injection" in error for error in custom["validation_errors"])


def test_get_policy_templates_without_database_returns_only_builtins() -> None:
    builtin: Final = [{"id": "baseline-pii-protection", "title": "Baseline"}]
    table: Final = MagicMock()
    with patch.object(
        policy_endpoints,
        "_load_effective_policy_templates",
        AsyncMock(return_value=builtin),
    ):
        response: Final = _client(table, database=False).get("/policy/templates")

    assert response.status_code == 200
    assert response.json() == [{**builtin[0], "source": "builtin", "editable": False}]


def test_proxy_admin_can_create_custom_template(template_table: MagicMock) -> None:
    with (
        patch.object(
            PolicyValidator,
            "get_available_guardrails",
            return_value={"pii-filter", "prompt-injection", "audit-log"},
        ),
        patch.object(
            policy_endpoints,
            "get_policy_registry",
            return_value=MagicMock(is_initialized=MagicMock(return_value=False)),
        ),
    ):
        response: Final = _client(template_table).post(
            "/policy/templates/custom",
            json=_request_payload(),
        )

    assert response.status_code == 200, response.text
    assert response.json()["template_id"] == "tpl-1"
    create_call: Final = template_table.create.await_args
    assert create_call is not None
    assert create_call.kwargs["data"]["created_by"] == "admin-1"
    assert create_call.kwargs["data"]["updated_by"] == "admin-1"


def test_only_proxy_admin_can_write_custom_templates(template_table: MagicMock) -> None:
    response: Final = _client(template_table, role=LitellmUserRoles.PROXY_ADMIN_VIEW_ONLY).post(
        "/policy/templates/custom",
        json=_request_payload(),
    )

    assert response.status_code == 403
    template_table.create.assert_not_called()


def test_create_requires_database_after_authorization(template_table: MagicMock) -> None:
    response: Final = _client(template_table, database=False).post(
        "/policy/templates/custom",
        json=_request_payload(),
    )

    assert response.status_code == 500
    assert response.json()["detail"] == {"error": "Database not connected. Please connect a database."}
    template_table.create.assert_not_called()


def test_create_rejects_unknown_guardrail_before_writing(template_table: MagicMock) -> None:
    with patch.object(
        PolicyValidator,
        "get_available_guardrails",
        return_value={"pii-filter"},
    ):
        response: Final = _client(template_table).post(
            "/policy/templates/custom",
            json=_request_payload(guardrails_add=["pii-filter", "missing-guardrail"]),
        )

    assert response.status_code == 400
    assert "missing-guardrail" in response.text
    template_table.create.assert_not_called()


def test_create_rejects_missing_inherited_policy(template_table: MagicMock) -> None:
    registry: Final = MagicMock()
    registry.is_initialized.return_value = False
    with (
        patch.object(
            PolicyValidator,
            "get_available_guardrails",
            return_value={"pii-filter", "prompt-injection", "audit-log"},
        ),
        patch.object(policy_endpoints, "get_policy_registry", return_value=registry),
    ):
        response: Final = _client(template_table).post(
            "/policy/templates/custom",
            json=_request_payload(inherit="missing-parent"),
        )

    assert response.status_code == 400
    assert "Parent policy 'missing-parent' not found" in response.text
    template_table.create.assert_not_called()


def test_create_rejects_pipeline_step_missing_from_guardrails_add(template_table: MagicMock) -> None:
    with (
        patch.object(
            PolicyValidator,
            "get_available_guardrails",
            return_value={"pii-filter", "prompt-injection", "audit-log"},
        ),
        patch.object(
            policy_endpoints,
            "get_policy_registry",
            return_value=MagicMock(is_initialized=MagicMock(return_value=False)),
        ),
    ):
        response: Final = _client(template_table).post(
            "/policy/templates/custom",
            json=_request_payload(
                pipeline={
                    "mode": "pre_call",
                    "steps": [
                        {
                            "guardrail": "audit-log",
                            "on_pass": "next",
                            "on_fail": "block",
                        }
                    ],
                }
            ),
        )

    assert response.status_code == 400
    assert "not in the policy's guardrails.add list" in response.text
    template_table.create.assert_not_called()


def test_create_maps_duplicate_name_to_conflict(template_table: MagicMock) -> None:
    template_table.create.side_effect = _UniqueViolation("Unique constraint failed")
    with (
        patch.object(
            PolicyValidator,
            "get_available_guardrails",
            return_value={"pii-filter", "prompt-injection", "audit-log"},
        ),
        patch.object(
            policy_endpoints,
            "get_policy_registry",
            return_value=MagicMock(is_initialized=MagicMock(return_value=False)),
        ),
    ):
        response: Final = _client(template_table).post(
            "/policy/templates/custom",
            json=_request_payload(),
        )

    assert response.status_code == 409
    assert "already exists" in response.text


def test_create_rejects_case_insensitive_duplicate_custom_name(template_table: MagicMock) -> None:
    template_table.find_many.return_value = [_template_row(template_name="support template")]
    with (
        patch.object(
            PolicyValidator,
            "get_available_guardrails",
            return_value={"pii-filter", "prompt-injection", "audit-log"},
        ),
        patch.object(
            policy_endpoints,
            "get_policy_registry",
            return_value=MagicMock(is_initialized=MagicMock(return_value=False)),
        ),
    ):
        response: Final = _client(template_table).post(
            "/policy/templates/custom",
            json=_request_payload(template_name="Support Template"),
        )

    assert response.status_code == 409
    template_table.create.assert_not_called()


def test_create_rejects_name_that_matches_a_builtin_template(template_table: MagicMock) -> None:
    with (
        patch.object(
            PolicyValidator,
            "get_available_guardrails",
            return_value={"pii-filter", "prompt-injection", "audit-log"},
        ),
        patch.object(
            policy_endpoints,
            "get_policy_registry",
            return_value=MagicMock(is_initialized=MagicMock(return_value=False)),
        ),
    ):
        response: Final = _client(template_table).post(
            "/policy/templates/custom",
            json=_request_payload(template_name="Baseline PII Protection"),
        )

    assert response.status_code == 409
    template_table.create.assert_not_called()


def test_update_and_delete_custom_template(template_table: MagicMock) -> None:
    template_table.find_unique.return_value = _template_row()
    template_table.delete_many.return_value = 1
    client: Final = _client(template_table)

    with (
        patch.object(
            PolicyValidator,
            "get_available_guardrails",
            return_value={"pii-filter", "prompt-injection", "audit-log"},
        ),
        patch.object(
            policy_endpoints,
            "get_policy_registry",
            return_value=MagicMock(is_initialized=MagicMock(return_value=False)),
        ),
    ):
        update_response: Final = client.put(
            "/policy/templates/custom/tpl-1",
            json=_request_payload(template_name="Renamed Template"),
        )
    delete_response: Final = client.delete("/policy/templates/custom/tpl-1")

    assert update_response.status_code == 200, update_response.text
    assert delete_response.status_code == 200
    template_table.update.assert_awaited_once()
    template_table.delete_many.assert_awaited_once_with(where={"template_id": "tpl-1"})


def test_ai_template_suggestions_include_custom_templates(template_table: MagicMock) -> None:
    template_table.find_many.return_value = [_template_row()]
    builtin: Final = [{"id": "baseline-pii-protection", "title": "Baseline"}]
    suggestion: Final = {
        "selected_templates": [{"template_id": "custom:tpl-1", "reason": "matches"}],
        "explanation": "ok",
    }

    with (
        patch.object(
            policy_endpoints,
            "_load_effective_policy_templates",
            AsyncMock(return_value=builtin),
        ),
        patch(
            "litellm.proxy.management_endpoints.policy_endpoints.ai_policy_suggester.AiPolicySuggester.suggest",
            AsyncMock(return_value=suggestion),
        ) as suggest,
    ):
        response: Final = _client(template_table).post(
            "/policy/templates/suggest",
            json={"description": "protect personal data"},
        )

    assert response.status_code == 200
    assert response.json() == suggestion
    assert suggest.await_args is not None
    suggested_templates: Final = suggest.await_args.kwargs["templates"]
    assert [template["id"] for template in suggested_templates] == [
        "baseline-pii-protection",
        "custom:tpl-1",
    ]


def test_ai_category_suggestions_use_builtin_and_custom_template_categories(template_table: MagicMock) -> None:
    template_table.find_many.return_value = [_template_row()]
    builtin: Final = [{"id": "baseline-pii-protection", "title": "Baseline", "tags": ["PII Protection"]}]
    suggestion: Final = PolicyTemplateCategorySuggestion(
        categories=("PII Protection", "Security"),
        reused_categories=("PII Protection", "Security"),
        new_categories=(),
        reason="Matches existing categories",
    )

    with (
        patch.object(
            policy_endpoints,
            "_load_effective_policy_templates",
            AsyncMock(return_value=builtin),
        ),
        patch(
            "litellm.proxy.management_endpoints.policy_endpoints.ai_policy_category_suggester.AiPolicyCategorySuggester.suggest",
            AsyncMock(return_value=suggestion),
        ) as suggest,
    ):
        response: Final = _client(template_table).post(
            "/policy/templates/suggest-categories",
            json={
                "template_name": "Support PII Policy",
                "description": "Protect personal data",
                "example_sentences": ["my SSN is 123-45-6789"],
                "guardrails": ["pii-filter"],
                "model": "gpt-5.1",
            },
        )

    assert response.status_code == 200
    assert response.json() == {
        "categories": ["PII Protection", "Security"],
        "reused_categories": ["PII Protection", "Security"],
        "new_categories": [],
        "reason": "Matches existing categories",
    }
    assert suggest.await_args is not None
    assert suggest.await_args.kwargs == {
        "template_name": "Support PII Policy",
        "description": "Protect personal data",
        "example_sentences": ("my SSN is 123-45-6789",),
        "guardrails": ("pii-filter",),
        "existing_categories": ("PII Protection", "Security", "Content Safety"),
        "model": "gpt-5.1",
    }
