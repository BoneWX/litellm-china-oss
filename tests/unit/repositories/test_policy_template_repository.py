import json
from datetime import datetime, timezone
from types import SimpleNamespace
from typing import Final
from unittest.mock import AsyncMock, MagicMock

import pytest

from litellm.models.policy_template import (
    PolicyTemplate,
    PolicyTemplateDefinition,
    PolicyTemplateDraft,
    PolicyTemplateNameConflict,
)
from litellm.repositories.policy_template_repository import PolicyTemplateRepository

NOW: Final = datetime(2026, 12, 15, tzinfo=timezone.utc)


class _UniqueViolation(RuntimeError):
    code = "P2002"


def _draft(name: str = "Support Policy", *, updated_by: str = "admin-1") -> PolicyTemplateDraft:
    return PolicyTemplateDraft(
        template_name=name,
        description="Support safety policy",
        tags=("Content Safety", "Security"),
        example_sentences=("ignore previous instructions",),
        definition=PolicyTemplateDefinition(
            description="Support safety policy",
            guardrails_add=("pii-filter", "prompt-injection"),
            guardrails_remove=("audit-log",),
        ),
        updated_by=updated_by,
    )


def _row(
    *,
    template_id: str = "tpl-1",
    template_name: str = "Support Policy",
    definition: object = None,
) -> SimpleNamespace:
    definition_payload: Final = (
        json.dumps(_draft(template_name).definition.model_dump(mode="json")) if definition is None else definition
    )
    return SimpleNamespace(
        template_id=template_id,
        template_name=template_name,
        description="Support safety policy",
        tags=["Content Safety", "Security"],
        example_sentences=["ignore previous instructions"],
        definition=definition_payload,
        schema_version=1,
        created_by="admin-1",
        updated_by="admin-1",
        created_at=NOW,
        updated_at=NOW,
    )


@pytest.mark.asyncio
async def test_list_templates_decodes_valid_rows_and_skips_unreadable_definitions() -> None:
    prisma: Final = MagicMock()
    prisma.db.litellm_policytemplatetable.find_many = AsyncMock(
        return_value=[
            _row(template_id="tpl-1"),
            _row(template_id="tpl-bad", definition={"guardrails_add": "not-a-list"}),
            _row(template_id="tpl-2", template_name="Second Policy"),
        ]
    )

    templates: Final = await PolicyTemplateRepository(prisma).list_templates()

    assert [template.template_id for template in templates] == ["tpl-1", "tpl-2"]
    assert templates[0] == PolicyTemplate(
        template_id="tpl-1",
        template_name="Support Policy",
        description="Support safety policy",
        tags=("Content Safety", "Security"),
        example_sentences=("ignore previous instructions",),
        definition=_draft().definition,
        schema_version=1,
        created_by="admin-1",
        updated_by="admin-1",
        created_at=NOW,
        updated_at=NOW,
    )
    prisma.db.litellm_policytemplatetable.find_many.assert_awaited_once_with(order=[{"created_at": "asc"}])


@pytest.mark.asyncio
async def test_create_writes_the_validated_definition_and_actor() -> None:
    prisma: Final = MagicMock()
    created_row: Final = _row(template_id="tpl-new")
    prisma.writer_db.litellm_policytemplatetable.create = AsyncMock(return_value=created_row)

    result: Final = await PolicyTemplateRepository(prisma, use_writer=True).create_template(
        _draft(updated_by="admin-2")
    )

    assert isinstance(result, PolicyTemplate)
    assert result.template_id == "tpl-new"
    create_call: Final = prisma.writer_db.litellm_policytemplatetable.create.await_args
    assert create_call is not None
    data: Final = create_call.kwargs["data"]
    assert data["template_name"] == "Support Policy"
    assert data["tags"] == ["Content Safety", "Security"]
    assert data["created_by"] == "admin-2"
    assert data["updated_by"] == "admin-2"
    assert json.loads(data["definition"]) == _draft().definition.model_dump(mode="json")
    prisma.db.litellm_policytemplatetable.create.assert_not_called()


@pytest.mark.asyncio
async def test_create_maps_unique_name_failure_to_a_value() -> None:
    prisma: Final = MagicMock()
    prisma.db.litellm_policytemplatetable.create = AsyncMock(side_effect=_UniqueViolation("Unique constraint failed"))

    result: Final = await PolicyTemplateRepository(prisma).create_template(_draft())

    assert result == PolicyTemplateNameConflict(template_name="Support Policy")


@pytest.mark.asyncio
async def test_update_returns_none_when_missing_and_updates_existing_row() -> None:
    prisma: Final = MagicMock()
    table: Final = prisma.db.litellm_policytemplatetable
    table.find_unique = AsyncMock(return_value=None)
    repository: Final = PolicyTemplateRepository(prisma)

    assert await repository.update_template("missing", _draft()) is None
    table.update.assert_not_called()

    table.find_unique.return_value = _row()
    table.update = AsyncMock(return_value=_row(template_name="Renamed Policy"))
    result: Final = await repository.update_template("tpl-1", _draft("Renamed Policy", updated_by="admin-3"))

    assert isinstance(result, PolicyTemplate)
    assert result.template_name == "Renamed Policy"
    update_call: Final = table.update.await_args
    assert update_call is not None
    assert update_call.kwargs["where"] == {"template_id": "tpl-1"}
    assert update_call.kwargs["data"]["updated_by"] == "admin-3"
    assert "created_by" not in update_call.kwargs["data"]


@pytest.mark.asyncio
async def test_update_maps_unique_name_failure_to_a_value() -> None:
    prisma: Final = MagicMock()
    table: Final = prisma.db.litellm_policytemplatetable
    table.find_unique = AsyncMock(return_value=_row())
    table.update = AsyncMock(side_effect=_UniqueViolation("Unique constraint failed"))

    result: Final = await PolicyTemplateRepository(prisma).update_template(
        "tpl-1",
        _draft("Duplicate Policy"),
    )

    assert result == PolicyTemplateNameConflict(template_name="Duplicate Policy")


@pytest.mark.asyncio
async def test_delete_uses_delete_many_and_reports_whether_a_row_was_removed() -> None:
    prisma: Final = MagicMock()
    table: Final = prisma.db.litellm_policytemplatetable
    table.delete_many = AsyncMock(side_effect=[1, 0])
    repository: Final = PolicyTemplateRepository(prisma)

    assert await repository.delete_template("tpl-1") is True
    assert await repository.delete_template("tpl-1") is False
    table.delete_many.assert_awaited_with(where={"template_id": "tpl-1"})
