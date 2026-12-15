from pydantic import ConfigDict, Field, field_validator

from litellm.models.policy_template import PolicyTemplateDefinition, PolicyTemplateDraft
from litellm.types.llms.base import LiteLLMBaseModel
from litellm.types.proxy.policy_engine.pipeline_types import GuardrailPipeline
from litellm.types.proxy.policy_engine.policy_types import PolicyCondition


class PolicyTemplateWriteRequest(LiteLLMBaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    template_name: str = Field(min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=2000)
    tags: tuple[str, ...] = Field(default=(), max_length=20)
    example_sentences: tuple[str, ...] = Field(default=(), max_length=50)
    inherit: str | None = Field(default=None, max_length=120)
    guardrails_add: tuple[str, ...] = Field(default=(), max_length=100)
    guardrails_remove: tuple[str, ...] = Field(default=(), max_length=100)
    condition: PolicyCondition | None = None
    pipeline: GuardrailPipeline | None = None

    def to_draft(self, actor: str | None) -> PolicyTemplateDraft:
        definition: PolicyTemplateDefinition = PolicyTemplateDefinition(
            inherit=self.inherit,
            description=self.description,
            guardrails_add=self.guardrails_add,
            guardrails_remove=self.guardrails_remove,
            condition=self.condition,
            pipeline=self.pipeline,
        )
        return PolicyTemplateDraft(
            template_name=self.template_name,
            description=self.description,
            tags=self.tags,
            example_sentences=self.example_sentences,
            definition=definition,
            updated_by=actor,
        )


def _normalize_text_values(values: tuple[str, ...]) -> tuple[str, ...]:
    return tuple(dict.fromkeys(value.strip() for value in values if value.strip()))


class SuggestTemplateCategoriesRequest(LiteLLMBaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    template_name: str = Field(min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=2000)
    example_sentences: tuple[str, ...] = Field(default=(), max_length=50)
    guardrails: tuple[str, ...] = Field(default=(), max_length=100)
    model: str | None = Field(default=None, max_length=200)

    @field_validator("template_name")
    @classmethod
    def _normalize_template_name(cls, value: str) -> str:
        stripped: str = value.strip()
        if not stripped:
            raise ValueError("template_name must not be blank")
        return stripped

    @field_validator("description", "model")
    @classmethod
    def _normalize_optional_text(cls, value: str | None) -> str | None:
        if value is None:
            return None
        stripped: str = value.strip()
        return stripped or None

    @field_validator("example_sentences", "guardrails")
    @classmethod
    def _normalize_lists(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        return _normalize_text_values(value)


class PolicyTemplateCategorySuggestion(LiteLLMBaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    categories: tuple[str, ...]
    reused_categories: tuple[str, ...]
    new_categories: tuple[str, ...]
    reason: str
