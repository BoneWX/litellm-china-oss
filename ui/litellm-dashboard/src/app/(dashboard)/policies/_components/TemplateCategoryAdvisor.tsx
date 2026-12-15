"use client";

import React, { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { Sparkles } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { UiLoadingSpinner } from "@/components/ui/ui-loading-spinner";
import { SearchSelect } from "@/components/shared/SearchSelect";
import { modelHubCall, suggestPolicyTemplateCategories } from "@/components/networking";
import { PolicyTemplateCategorySuggestion, SuggestPolicyTemplateCategoriesRequest } from "@/components/policies/types";
import { toast } from "@/lib/toast";

interface TemplateCategoryAdvisorProps {
  accessToken: string | null;
  templateName: string;
  description: string;
  exampleSentences: string[];
  guardrails: string[];
  currentCategories: string[];
  onApplyCategories: (categories: string[]) => void;
}

const extractModelGroups = (response: unknown): string[] => {
  if (typeof response !== "object" || response === null || !("data" in response)) {
    return [];
  }
  const data = response.data;
  if (!Array.isArray(data)) {
    return [];
  }
  const names = data.flatMap((item) => {
    if (typeof item !== "object" || item === null || !("model_group" in item)) {
      return [];
    }
    const modelGroup = item.model_group;
    return typeof modelGroup === "string" && modelGroup.trim() ? [modelGroup.trim()] : [];
  });
  return Array.from(new Set(names)).sort();
};

const resolveSelectedModel = (current: string | null, fetchedModels: string[]): string | null => {
  if (current && fetchedModels.includes(current)) {
    return current;
  }
  if (fetchedModels.length === 1) {
    return fetchedModels[0];
  }
  return null;
};

export const mergeTemplateCategories = (current: string[], suggested: string[]): string[] => {
  const seen = new Set(current.map((category) => category.trim().toLowerCase()).filter(Boolean));
  const additions = suggested.filter((category) => {
    const normalized = category.trim().toLowerCase();
    if (!normalized || seen.has(normalized)) {
      return false;
    }
    seen.add(normalized);
    return true;
  });
  return [...current, ...additions];
};

const TemplateCategoryAdvisor: React.FC<TemplateCategoryAdvisorProps> = ({
  accessToken,
  templateName,
  description,
  exampleSentences,
  guardrails,
  currentCategories,
  onApplyCategories,
}) => {
  const { t } = useTranslation();
  const [isOpen, setIsOpen] = useState(false);
  const [models, setModels] = useState<string[]>([]);
  const [selectedModel, setSelectedModel] = useState<string | null>(null);
  const [isLoadingModels, setIsLoadingModels] = useState(false);
  const [isSuggesting, setIsSuggesting] = useState(false);
  const [suggestion, setSuggestion] = useState<PolicyTemplateCategorySuggestion | null>(null);
  const [suggestionContextKey, setSuggestionContextKey] = useState<string | null>(null);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const contextKey = JSON.stringify([templateName, description, exampleSentences, guardrails]);
  const currentSuggestion = suggestionContextKey === contextKey ? suggestion : null;

  useEffect(() => {
    if (!isOpen || !accessToken) {
      return;
    }
    let cancelled = false;
    modelHubCall(accessToken)
      .then((response: unknown) => {
        if (cancelled) return;
        const fetchedModels = extractModelGroups(response);
        setModels(fetchedModels);
        setSelectedModel((current) => resolveSelectedModel(current, fetchedModels));
      })
      .catch((error: unknown) => {
        console.error("Failed to load models for category suggestion:", error);
        if (!cancelled) {
          setErrorMessage(t("policies.templateForm.aiCategories.loadModelsFailed"));
        }
      })
      .finally(() => {
        if (!cancelled) {
          setIsLoadingModels(false);
        }
      });
    return () => {
      cancelled = true;
    };
  }, [isOpen, accessToken, t]);

  const handleClose = () => {
    setIsOpen(false);
    setSuggestion(null);
    setErrorMessage(null);
  };

  const handleToggle = () => {
    if (isOpen) {
      handleClose();
      return;
    }
    setErrorMessage(null);
    if (accessToken) {
      setIsLoadingModels(true);
    }
    setIsOpen(true);
  };

  const handleSuggest = async () => {
    if (!accessToken || !selectedModel || !templateName.trim()) {
      return;
    }
    setIsSuggesting(true);
    setErrorMessage(null);
    try {
      const payload: SuggestPolicyTemplateCategoriesRequest = {
        template_name: templateName.trim(),
        description: description.trim() || undefined,
        example_sentences: exampleSentences.map((sentence) => sentence.trim()).filter(Boolean),
        guardrails,
        model: selectedModel,
      };
      const result = await suggestPolicyTemplateCategories(accessToken, payload);
      if (result.categories.length === 0) {
        setSuggestion(null);
        setSuggestionContextKey(null);
        setErrorMessage(t("policies.templateForm.aiCategories.noSuggestion"));
        return;
      }
      setSuggestion(result);
      setSuggestionContextKey(contextKey);
    } catch (error) {
      console.error("Failed to suggest policy template categories:", error);
      setSuggestion(null);
      setSuggestionContextKey(null);
      const message =
        error instanceof Error && error.message
          ? error.message
          : t("policies.templateForm.aiCategories.generateFailed");
      setErrorMessage(message);
      toast.error(t("policies.templateForm.aiCategories.generateFailed"));
    } finally {
      setIsSuggesting(false);
    }
  };

  const handleApply = () => {
    if (!currentSuggestion) {
      return;
    }
    onApplyCategories(mergeTemplateCategories(currentCategories, currentSuggestion.categories));
    handleClose();
  };

  const isModelReady = Boolean(accessToken && selectedModel && !isLoadingModels);
  const hasRequiredContext = Boolean(isModelReady && templateName.trim());
  const canSuggest = hasRequiredContext && !isSuggesting;

  return (
    <div className="space-y-2">
      <Button
        type="button"
        variant="outline"
        size="sm"
        className="h-7 gap-1.5 px-2 text-xs"
        onClick={handleToggle}
        aria-expanded={isOpen}
      >
        <Sparkles className="size-3.5" />
        {t("policies.templateForm.aiCategories.button")}
      </Button>

      {isOpen && (
        <div className="w-full rounded-lg border border-border bg-muted/40 p-3 text-left">
          <div className="flex items-center justify-between gap-2">
            <span className="text-xs font-semibold text-foreground">
              {t("policies.templateForm.aiCategories.title")}
            </span>
            <button type="button" className="text-xs text-muted-foreground hover:text-foreground" onClick={handleClose}>
              {t("policies.templateForm.aiCategories.close")}
            </button>
          </div>

          <div className="mt-2 flex flex-col gap-2 sm:flex-row sm:items-center">
            <div className="min-w-0 flex-1">
              <SearchSelect
                aria-label={t("policies.templateForm.aiCategories.modelLabel")}
                options={models.map((model) => ({ label: model, value: model }))}
                value={selectedModel}
                onValueChange={setSelectedModel}
                placeholder={
                  isLoadingModels
                    ? t("policies.templateForm.aiCategories.modelLoading")
                    : t("policies.templateForm.aiCategories.modelPlaceholder")
                }
                emptyText={t("policies.templateForm.aiCategories.noModels")}
                disabled={isLoadingModels || models.length === 0}
              />
            </div>
            <Button type="button" size="sm" onClick={handleSuggest} disabled={!canSuggest}>
              {isSuggesting && <UiLoadingSpinner className="size-3.5" />}
              {currentSuggestion
                ? t("policies.templateForm.aiCategories.regenerate")
                : t("policies.templateForm.aiCategories.generate")}
            </Button>
          </div>

          {!templateName.trim() && (
            <p className="mt-2 text-xs text-muted-foreground">
              {t("policies.templateForm.aiCategories.contextRequired")}
            </p>
          )}
          {!isLoadingModels && models.length === 0 && (
            <p className="mt-2 text-xs text-muted-foreground">{t("policies.templateForm.aiCategories.noModels")}</p>
          )}
          {errorMessage && <p className="mt-2 text-xs text-destructive">{errorMessage}</p>}

          {currentSuggestion && (
            <div className="mt-3 space-y-2 rounded-md border border-border bg-background p-3">
              <div className="flex flex-wrap gap-1.5">
                {currentSuggestion.categories.map((category) => {
                  const isNew = currentSuggestion.new_categories.includes(category);
                  return (
                    <Badge key={category} variant={isNew ? "default" : "secondary"}>
                      {category}
                      <span className="ml-1 opacity-75">
                        {isNew
                          ? t("policies.templateForm.aiCategories.newBadge")
                          : t("policies.templateForm.aiCategories.existingBadge")}
                      </span>
                    </Badge>
                  );
                })}
              </div>
              {currentSuggestion.reason && (
                <p className="text-xs text-muted-foreground">
                  <span className="font-medium text-foreground">
                    {t("policies.templateForm.aiCategories.reasonTitle")}:{" "}
                  </span>
                  {currentSuggestion.reason}
                </p>
              )}
              <div className="flex flex-wrap items-center gap-2">
                <Button type="button" size="sm" onClick={handleApply}>
                  {t("policies.templateForm.aiCategories.apply")}
                </Button>
                <span className="text-xs text-muted-foreground">{t("policies.templateForm.aiCategories.hint")}</span>
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  );
};

export default TemplateCategoryAdvisor;
