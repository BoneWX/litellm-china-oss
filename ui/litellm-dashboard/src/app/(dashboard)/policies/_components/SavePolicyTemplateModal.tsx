"use client";

import React, { useState } from "react";
import { useTranslation } from "react-i18next";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { FieldGroup } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { UiLoadingSpinner } from "@/components/ui/ui-loading-spinner";
import { PolicyTemplateDefinition, PolicyTemplateWriteRequest } from "@/components/policies/types";
import { createPolicyTemplate } from "@/components/networking";
import { toast } from "@/lib/toast";
import { TokenSelect } from "./TokenSelect";
import TemplateCategoryAdvisor from "./TemplateCategoryAdvisor";

interface SavePolicyTemplateModalProps {
  visible: boolean;
  accessToken: string | null;
  knownTags: string[];
  defaultName?: string;
  defaultDescription?: string;
  definition: PolicyTemplateDefinition;
  onClose: () => void;
  onSuccess?: () => void;
}

const splitLines = (value: string): string[] =>
  value
    .split("\n")
    .map((line) => line.trim())
    .filter(Boolean);

const SavePolicyTemplateModal: React.FC<SavePolicyTemplateModalProps> = ({
  visible,
  accessToken,
  knownTags,
  defaultName = "",
  defaultDescription = "",
  definition,
  onClose,
  onSuccess,
}) => {
  const { t } = useTranslation();
  const [templateName, setTemplateName] = useState(defaultName);
  const [description, setDescription] = useState(defaultDescription);
  const [tags, setTags] = useState<string[]>([]);
  const [examples, setExamples] = useState("");
  const [isSubmitting, setIsSubmitting] = useState(false);

  const handleSubmit = async () => {
    if (!accessToken) return;
    const trimmedName = templateName.trim();
    if (!trimmedName) {
      toast.error(t("policies.templateForm.errors.nameRequired"));
      return;
    }

    const request: PolicyTemplateWriteRequest = {
      ...definition,
      template_name: trimmedName,
      description: description.trim() || definition.description || undefined,
      tags,
      example_sentences: splitLines(examples),
    };

    setIsSubmitting(true);
    try {
      await createPolicyTemplate(accessToken, request);
      toast.success(t("policies.templateForm.toasts.created"));
      onSuccess?.();
      onClose();
    } catch (error) {
      toast.error(error instanceof Error ? error.message : t("policies.templateForm.toasts.saveFailed"));
    } finally {
      setIsSubmitting(false);
    }
  };

  return (
    <Dialog open={visible} onOpenChange={(open) => !open && !isSubmitting && onClose()}>
      <DialogContent className="max-h-[calc(100dvh-2rem)] overflow-y-auto sm:max-w-[620px]">
        <DialogHeader>
          <DialogTitle>{t("policies.saveTemplateModal.title")}</DialogTitle>
        </DialogHeader>
        <FieldGroup>
          <div className="space-y-2">
            <label htmlFor="save-template-name" className="text-sm font-medium">
              {t("policies.templateForm.fields.name")}
            </label>
            <Input
              id="save-template-name"
              value={templateName}
              onChange={(event) => setTemplateName(event.target.value)}
              placeholder={t("policies.templateForm.fields.namePlaceholder")}
            />
          </div>
          <div className="space-y-2">
            <label htmlFor="save-template-description" className="text-sm font-medium">
              {t("policies.templateForm.fields.description")}
            </label>
            <Textarea
              id="save-template-description"
              value={description}
              onChange={(event) => setDescription(event.target.value)}
              placeholder={t("policies.templateForm.fields.descriptionPlaceholder")}
              rows={3}
            />
          </div>
          <div className="space-y-2">
            <label htmlFor="save-template-tags" className="text-sm font-medium">
              {t("policies.templateForm.fields.categories")}
            </label>
            <TokenSelect
              id="save-template-tags"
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
              guardrails={Array.from(new Set(definition.guardrails_add))}
              currentCategories={tags}
              onApplyCategories={setTags}
            />
          </div>
          <div className="space-y-2">
            <label htmlFor="save-template-examples" className="text-sm font-medium">
              {t("policies.templateForm.fields.examples")}
            </label>
            <Textarea
              id="save-template-examples"
              value={examples}
              onChange={(event) => setExamples(event.target.value)}
              placeholder={t("policies.templateForm.fields.examplesPlaceholder")}
              rows={3}
            />
          </div>
        </FieldGroup>
        <DialogFooter>
          <Button variant="outline" onClick={onClose} disabled={isSubmitting}>
            {t("policies.addPolicyForm.buttons.cancel")}
          </Button>
          <Button onClick={handleSubmit} disabled={isSubmitting || !accessToken}>
            {isSubmitting && <UiLoadingSpinner className="size-4" />}
            {t("policies.saveTemplateModal.save")}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
};

export default SavePolicyTemplateModal;
