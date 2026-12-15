from pydantic import ConfigDict, Field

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
