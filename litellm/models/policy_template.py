from datetime import datetime
from typing import Protocol, TypeAlias

from pydantic import ConfigDict, Field, field_validator

from litellm.types.llms.base import LiteLLMBaseModel
from litellm.types.proxy.policy_engine import GuardrailPipeline, PolicyCondition


def _unique_nonempty(values: tuple[str, ...]) -> tuple[str, ...]:
    stripped: tuple[str, ...] = tuple(value.strip() for value in values)
    return tuple(dict.fromkeys(value for value in stripped if value))


class PolicyTemplateDefinition(LiteLLMBaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    inherit: str | None = None
    description: str | None = None
    guardrails_add: tuple[str, ...] = ()
    guardrails_remove: tuple[str, ...] = ()
    condition: PolicyCondition | None = None
    pipeline: GuardrailPipeline | None = None

    @field_validator("guardrails_add", "guardrails_remove")
    @classmethod
    def _normalize_guardrail_names(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        return _unique_nonempty(value)


class PolicyTemplateDraft(LiteLLMBaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    template_name: str = Field(min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=2000)
    tags: tuple[str, ...] = Field(default=(), max_length=20)
    example_sentences: tuple[str, ...] = Field(default=(), max_length=50)
    definition: PolicyTemplateDefinition
    schema_version: int = Field(default=1, ge=1)
    updated_by: str | None = None

    @field_validator("template_name")
    @classmethod
    def _normalize_template_name(cls, value: str) -> str:
        stripped: str = value.strip()
        if not stripped:
            raise ValueError("template_name must not be blank")
        return stripped

    @field_validator("description")
    @classmethod
    def _normalize_description(cls, value: str | None) -> str | None:
        if value is None:
            return None
        stripped: str = value.strip()
        return stripped or None

    @field_validator("tags", "example_sentences")
    @classmethod
    def _normalize_text_values(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        normalized: tuple[str, ...] = _unique_nonempty(value)
        if any(len(item) > 1000 for item in normalized):
            raise ValueError("template text values must be 1000 characters or fewer")
        return normalized


class PolicyTemplate(PolicyTemplateDraft):
    model_config = ConfigDict(frozen=True, extra="forbid")

    template_id: str
    created_by: str | None = None
    created_at: datetime
    updated_at: datetime


class PolicyTemplateNameConflict(LiteLLMBaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    template_name: str


PolicyTemplateWriteResult: TypeAlias = PolicyTemplate | PolicyTemplateNameConflict
PolicyTemplateUpdateResult: TypeAlias = PolicyTemplate | PolicyTemplateNameConflict | None


class PolicyTemplateStore(Protocol):
    async def list_templates(self) -> tuple[PolicyTemplate, ...]: ...

    async def get_template(self, template_id: str) -> PolicyTemplate | None: ...

    async def create_template(self, draft: PolicyTemplateDraft) -> PolicyTemplateWriteResult: ...

    async def update_template(
        self,
        template_id: str,
        draft: PolicyTemplateDraft,
    ) -> PolicyTemplateUpdateResult: ...

    async def delete_template(self, template_id: str) -> bool: ...
