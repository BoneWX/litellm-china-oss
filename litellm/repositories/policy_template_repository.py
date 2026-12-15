import json
from collections.abc import Sequence
from datetime import datetime
from typing import TYPE_CHECKING, Final, Protocol, cast

from pydantic import ValidationError

from litellm._logging import verbose_proxy_logger
from litellm.models.policy_template import (
    PolicyTemplate,
    PolicyTemplateDefinition,
    PolicyTemplateDraft,
    PolicyTemplateNameConflict,
    PolicyTemplateUpdateResult,
    PolicyTemplateWriteResult,
)
from litellm.repositories.base_repository import is_unique_violation
from litellm.repositories.prisma_protocols import TableActions

if TYPE_CHECKING:
    from litellm.proxy.utils import PrismaClient


class _PolicyTemplateRow(Protocol):
    @property
    def template_id(self) -> str: ...

    @property
    def template_name(self) -> str: ...

    @property
    def description(self) -> str | None: ...

    @property
    def tags(self) -> Sequence[str] | None: ...

    @property
    def example_sentences(self) -> Sequence[str] | None: ...

    @property
    def definition(self) -> object: ...

    @property
    def schema_version(self) -> int: ...

    @property
    def created_by(self) -> str | None: ...

    @property
    def updated_by(self) -> str | None: ...

    @property
    def created_at(self) -> datetime: ...

    @property
    def updated_at(self) -> datetime: ...


class _PolicyTemplateDatabase(Protocol):
    @property
    def litellm_policytemplatetable(self) -> TableActions[_PolicyTemplateRow]: ...


def _parse_definition(raw: object) -> PolicyTemplateDefinition | None:
    try:
        parsed: Final = json.loads(raw) if isinstance(raw, str) else raw
        return PolicyTemplateDefinition.model_validate(parsed)
    except (json.JSONDecodeError, ValidationError) as error:
        verbose_proxy_logger.warning("Ignoring unreadable policy template definition: %s", error)
        return None


def _row_to_template(row: _PolicyTemplateRow) -> PolicyTemplate | None:
    definition: Final = _parse_definition(row.definition)
    if definition is None:
        return None
    try:
        return PolicyTemplate(
            template_id=row.template_id,
            template_name=row.template_name,
            description=row.description,
            tags=tuple(row.tags or ()),
            example_sentences=tuple(row.example_sentences or ()),
            definition=definition,
            schema_version=row.schema_version,
            created_by=row.created_by,
            updated_by=row.updated_by,
            updated_at=row.updated_at,
            created_at=row.created_at,
        )
    except ValidationError as error:
        verbose_proxy_logger.warning(
            "Ignoring invalid policy template '%s': %s",
            row.template_id,
            error,
        )
        return None


def _definition_payload(definition: PolicyTemplateDefinition) -> str:
    return json.dumps(definition.model_dump(mode="json"))


class PolicyTemplateRepository:
    def __init__(self, prisma_client: "PrismaClient", *, use_writer: bool = False) -> None:
        self._prisma_client: Final = prisma_client
        self._use_writer: Final = use_writer

    @property
    def _table(self) -> TableActions[_PolicyTemplateRow]:
        database: Final = self._prisma_client.writer_db if self._use_writer else self._prisma_client.db
        return cast(_PolicyTemplateDatabase, database).litellm_policytemplatetable

    async def list_templates(self) -> tuple[PolicyTemplate, ...]:
        rows: Final = await self._table.find_many(order=[{"created_at": "asc"}])
        return tuple(template for row in rows if (template := _row_to_template(row)) is not None)

    async def get_template(self, template_id: str) -> PolicyTemplate | None:
        row: Final = await self._table.find_unique(where={"template_id": template_id})
        return None if row is None else _row_to_template(row)

    async def create_template(self, draft: PolicyTemplateDraft) -> PolicyTemplateWriteResult:
        data: Final[dict[str, object]] = {
            "template_name": draft.template_name,
            "description": draft.description,
            "tags": list(draft.tags),
            "example_sentences": list(draft.example_sentences),
            "definition": _definition_payload(draft.definition),
            "schema_version": draft.schema_version,
            "created_by": draft.updated_by,
            "updated_by": draft.updated_by,
        }
        try:
            row: Final = await self._table.create(data=data)
        except Exception as error:
            if is_unique_violation(error):
                return PolicyTemplateNameConflict(template_name=draft.template_name)
            raise
        template: Final = _row_to_template(row)
        if template is None:
            raise ValueError("Stored policy template could not be parsed")
        return template

    async def update_template(
        self,
        template_id: str,
        draft: PolicyTemplateDraft,
    ) -> PolicyTemplateUpdateResult:
        existing: Final = await self._table.find_unique(where={"template_id": template_id})
        if existing is None:
            return None
        data: Final[dict[str, object]] = {
            "template_name": draft.template_name,
            "description": draft.description,
            "tags": list(draft.tags),
            "example_sentences": list(draft.example_sentences),
            "definition": _definition_payload(draft.definition),
            "schema_version": draft.schema_version,
            "updated_by": draft.updated_by,
        }
        try:
            row: Final = await self._table.update(where={"template_id": template_id}, data=data)
        except Exception as error:
            if is_unique_violation(error):
                return PolicyTemplateNameConflict(template_name=draft.template_name)
            raise
        if row is None:
            return None
        template: Final = _row_to_template(row)
        if template is None:
            raise ValueError("Stored policy template could not be parsed")
        return template

    async def delete_template(self, template_id: str) -> bool:
        deleted: Final = await self._table.delete_many(where={"template_id": template_id})
        return deleted > 0
