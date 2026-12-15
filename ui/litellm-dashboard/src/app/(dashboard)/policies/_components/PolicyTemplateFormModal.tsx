"use client";

import React, { useState } from "react";
import { useTranslation } from "react-i18next";
import { Alert, AlertDescription, AlertTitle } from "@/components/shared/Alert";
import { MultiSelect } from "@/components/shared/MultiSelect";
import { SearchSelect } from "@/components/shared/SearchSelect";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { FieldGroup, FieldLabel, FieldTitle } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { RadioGroup, RadioGroupItem } from "@/components/ui/radio-group";
import { Textarea } from "@/components/ui/textarea";
import { UiLoadingSpinner } from "@/components/ui/ui-loading-spinner";
import { Guardrail } from "@/components/guardrails/types";
import {
  GuardrailPipeline,
  Policy,
  PolicyTemplateCatalogItem,
  PolicyTemplateWriteRequest,
} from "@/components/policies/types";
import { createPolicyTemplate, updatePolicyTemplate } from "@/components/networking";
import { toast } from "@/lib/toast";
import PipelineFlowBuilder, { createDefaultStep } from "./pipeline_flow_builder";
import { TokenSelect } from "./TokenSelect";
import TemplateCategoryAdvisor from "./TemplateCategoryAdvisor";
import { Info } from "lucide-react";

interface PolicyTemplateFormModalProps {
  visible: boolean;
  template?: PolicyTemplateCatalogItem | null;
  existingPolicies: Policy[];
  availableGuardrails: Guardrail[];
  knownTags: string[];
  accessToken: string | null;
  onClose: () => void;
  onSuccess: () => void;
}

type TemplateMode = "simple" | "flow";

const defaultPipeline = (): GuardrailPipeline => ({
  mode: "pre_call",
  steps: [createDefaultStep()],
});

const advisorGuardrailsFor = (
  mode: TemplateMode,
  pipeline: GuardrailPipeline,
  guardrailsAdd: string[],
): string[] => {
  if (mode === "flow") {
    return Array.from(new Set(pipeline.steps.map((step) => step.guardrail).filter(Boolean)));
  }
  return Array.from(new Set(guardrailsAdd));
};

const splitLines = (value: string): string[] =>
  value
    .split("\n")
    .map((line) => line.trim())
    .filter(Boolean);

const getCustomTemplateId = (template?: PolicyTemplateCatalogItem | null): string | null =>
  template?.id.startsWith("custom:") ? template.id.slice("custom:".length) : null;

const PolicyTemplateFormModal: React.FC<PolicyTemplateFormModalProps> = ({
  visible,
  template,
  existingPolicies,
  availableGuardrails,
  knownTags,
  accessToken,
  onClose,
  onSuccess,
}) => {
  const { t } = useTranslation();
  const initialPolicy = template?.templateData;
  const [templateName, setTemplateName] = useState(template?.title ?? "");
  const [description, setDescription] = useState(template?.description ?? initialPolicy?.description ?? "");
  const [tags, setTags] = useState<string[]>(template?.tags ?? []);
  const [examples, setExamples] = useState((template?.example_sentences ?? []).join("\n"));
  const [mode, setMode] = useState<TemplateMode>(initialPolicy?.pipeline ? "flow" : "simple");
  const [inherit, setInherit] = useState<string | null>(initialPolicy?.inherit ?? null);
  const [guardrailsAdd, setGuardrailsAdd] = useState<string[]>(initialPolicy?.guardrails_add ?? []);
  const [guardrailsRemove, setGuardrailsRemove] = useState<string[]>(initialPolicy?.guardrails_remove ?? []);
  const [modelCondition, setModelCondition] = useState(initialPolicy?.condition?.model ?? "");
  const [pipeline, setPipeline] = useState<GuardrailPipeline>(initialPolicy?.pipeline ?? defaultPipeline());
  const [isSubmitting, setIsSubmitting] = useState(false);

  const guardrailOptions = availableGuardrails.flatMap((guardrail) =>
    guardrail.guardrail_name
      ? [{ label: guardrail.guardrail_name, value: guardrail.guardrail_name }]
      : [],
  );
  const policyOptions = existingPolicies.map((policy) => ({
    label: policy.policy_name,
    value: policy.policy_name,
  }));
  const advisorGuardrails = advisorGuardrailsFor(mode, pipeline, guardrailsAdd);

  const buildRequest = (): PolicyTemplateWriteRequest | null => {
    const trimmedName = templateName.trim();
    if (!trimmedName) {
      toast.error(t("policies.templateForm.errors.nameRequired"));
      return null;
    }

    if (mode === "flow") {
      if (pipeline.steps.some((step) => !step.guardrail)) {
        toast.error(t("policies.templateForm.errors.guardrailRequired"));
        return null;
      }
      const pipelineGuardrails = Array.from(new Set(pipeline.steps.map((step) => step.guardrail)));
      return {
        template_name: trimmedName,
        description: description.trim() || undefined,
        tags,
        example_sentences: splitLines(examples),
        inherit: undefined,
        guardrails_add: pipelineGuardrails,
        guardrails_remove: [],
        condition: undefined,
        pipeline,
      };
    }

    return {
      template_name: trimmedName,
      description: description.trim() || undefined,
      tags,
      example_sentences: splitLines(examples),
      inherit: inherit || undefined,
      guardrails_add: guardrailsAdd,
      guardrails_remove: guardrailsRemove,
      condition: modelCondition.trim() ? { model: modelCondition.trim() } : undefined,
      pipeline: null,
    };
  };

  const handleSubmit = async () => {
    if (!accessToken) return;
    const request = buildRequest();
    if (!request) return;

    setIsSubmitting(true);
    try {
      const templateId = getCustomTemplateId(template);
      if (templateId) {
        await updatePolicyTemplate(accessToken, templateId, request);
        toast.success(t("policies.templateForm.toasts.updated"));
      } else {
        await createPolicyTemplate(accessToken, request);
        toast.success(t("policies.templateForm.toasts.created"));
      }
      onSuccess();
      onClose();
    } catch (error) {
      toast.error(error instanceof Error ? error.message : t("policies.templateForm.toasts.saveFailed"));
    } finally {
      setIsSubmitting(false);
    }
  };

  return (
    <Dialog open={visible} onOpenChange={(open) => !open && !isSubmitting && onClose()}>
      <DialogContent className="max-h-[calc(100dvh-2rem)] overflow-y-auto sm:max-w-[900px]">
        <DialogHeader>
          <DialogTitle>
            {template ? t("policies.templateForm.titles.edit") : t("policies.templateForm.titles.create")}
          </DialogTitle>
        </DialogHeader>

        <FieldGroup>
          <div className="space-y-2">
            <label htmlFor="policy-template-name" className="text-sm font-medium">
              {t("policies.templateForm.fields.name")}
            </label>
            <Input
              id="policy-template-name"
              value={templateName}
              onChange={(event) => setTemplateName(event.target.value)}
              placeholder={t("policies.templateForm.fields.namePlaceholder")}
            />
          </div>
          <div className="space-y-2">
            <label htmlFor="policy-template-description" className="text-sm font-medium">
              {t("policies.templateForm.fields.description")}
            </label>
            <Textarea
              id="policy-template-description"
              value={description}
              onChange={(event) => setDescription(event.target.value)}
              placeholder={t("policies.templateForm.fields.descriptionPlaceholder")}
              rows={3}
            />
          </div>
          <div className="space-y-2">
            <label htmlFor="policy-template-tags" className="text-sm font-medium">
              {t("policies.templateForm.fields.categories")}
            </label>
            <TokenSelect
              id="policy-template-tags"
              value={tags}
              onValueChange={setTags}
              options={knownTags}
              allowCustomValues
              tokenSeparators={[","]}
              placeholder={t("policies.templateForm.fields.categoriesPlaceholder")}
            />
            <TemplateCategoryAdvisor
              accessToken={accessToken}
              templateName={templateName}
              description={description}
              exampleSentences={splitLines(examples)}
              guardrails={advisorGuardrails}
              currentCategories={tags}
              onApplyCategories={setTags}
            />
          </div>
          <div className="space-y-2">
            <label htmlFor="policy-template-examples" className="text-sm font-medium">
              {t("policies.templateForm.fields.examples")}
            </label>
            <Textarea
              id="policy-template-examples"
              value={examples}
              onChange={(event) => setExamples(event.target.value)}
              placeholder={t("policies.templateForm.fields.examplesPlaceholder")}
              rows={3}
            />
          </div>

          <div>
            <FieldTitle className="mb-2">{t("policies.templateForm.fields.mode")}</FieldTitle>
            <RadioGroup value={mode} onValueChange={(value) => setMode(value as TemplateMode)}>
              <FieldLabel className="font-normal">
                <RadioGroupItem value="simple" />
                {t("policies.addPolicyForm.modes.simple.title")}
              </FieldLabel>
              <FieldLabel className="font-normal">
                <RadioGroupItem value="flow" />
                {t("policies.addPolicyForm.modes.builder.title")}
              </FieldLabel>
            </RadioGroup>
          </div>

          {mode === "simple" ? (
            <>
              <div className="space-y-2">
                <span className="text-sm font-medium">{t("policies.addPolicyForm.fields.inherit")}</span>
                <SearchSelect
                  options={policyOptions}
                  value={inherit}
                  onValueChange={setInherit}
                  placeholder={t("policies.addPolicyForm.fields.inheritPlaceholder")}
                />
              </div>
              <div className="space-y-2">
                <span className="text-sm font-medium">{t("policies.addPolicyForm.fields.guardrailsAdd")}</span>
                <MultiSelect
                  options={guardrailOptions}
                  value={guardrailsAdd}
                  onValueChange={setGuardrailsAdd}
                  placeholder={t("policies.addPolicyForm.fields.guardrailsAddPlaceholder")}
                />
              </div>
              <div className="space-y-2">
                <span className="text-sm font-medium">{t("policies.addPolicyForm.fields.guardrailsRemove")}</span>
                <MultiSelect
                  options={guardrailOptions}
                  value={guardrailsRemove}
                  onValueChange={setGuardrailsRemove}
                  placeholder={t("policies.addPolicyForm.fields.guardrailsRemovePlaceholder")}
                />
              </div>
              <div className="space-y-2">
                <label htmlFor="policy-template-condition" className="text-sm font-medium">
                  {t("policies.addPolicyForm.fields.model")}
                </label>
                <Input
                  id="policy-template-condition"
                  value={modelCondition}
                  onChange={(event) => setModelCondition(event.target.value)}
                  placeholder={t("policies.addPolicyForm.fields.modelPlaceholder")}
                />
              </div>
            </>
          ) : (
            <>
              <Alert variant="info">
                <Info />
                <AlertTitle>{t("policies.templateForm.flowNotice.title")}</AlertTitle>
                <AlertDescription>{t("policies.templateForm.flowNotice.description")}</AlertDescription>
              </Alert>
              <PipelineFlowBuilder
                pipeline={pipeline}
                onChange={setPipeline}
                availableGuardrails={availableGuardrails}
              />
            </>
          )}
        </FieldGroup>

        <DialogFooter>
          <Button variant="outline" onClick={onClose} disabled={isSubmitting}>
            {t("policies.templateForm.buttons.cancel")}
          </Button>
          <Button onClick={handleSubmit} disabled={isSubmitting || !accessToken}>
            {isSubmitting && <UiLoadingSpinner className="size-4" />}
            {template ? t("policies.templateForm.buttons.update") : t("policies.templateForm.buttons.create")}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
};

export default PolicyTemplateFormModal;
