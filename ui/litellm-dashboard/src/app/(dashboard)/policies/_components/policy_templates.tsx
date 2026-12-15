import { useTerminology } from "@/contexts/TerminologyContext";
import React, { useState, useEffect, useMemo } from "react";
import { useTranslation } from "react-i18next";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Checkbox } from "@/components/ui/checkbox";
import { Skeleton } from "@/components/ui/skeleton";
import { Switch } from "@/components/ui/switch";
import { toast } from "@/lib/toast";
import {
  ShieldCheck,
  ShieldAlert,
  FlaskConical,
  CircleDollarSign,
  CheckCircle2,
  Pencil,
  Plus,
  Trash2,
} from "lucide-react";
import { deletePolicyTemplate, getPolicyTemplates } from "@/components/networking";
import { useUISettings } from "@/app/(dashboard)/hooks/uiSettings/useUISettings";
import { useUpdateUISettings } from "@/app/(dashboard)/hooks/uiSettings/useUpdateUISettings";
import { Policy, PolicyTemplateCatalogItem } from "@/components/policies/types";
import { Guardrail } from "@/components/guardrails/types";
import DeleteResourceModal from "@/components/common_components/DeleteResourceModal";
import {
  localizePolicyTemplate,
  localizePolicyTemplateComplexity,
  localizePolicyTemplateTag,
} from "@/i18n/policyTemplateLocalization";
import PolicyTemplateFormModal from "./PolicyTemplateFormModal";

interface PolicyTemplateCardProps {
  title: string;
  description: string;
  icon: React.ComponentType<{ className?: string }>;
  iconColor: string;
  iconBg: string;
  guardrails: string[];
  tags: string[];
  inherits?: string | null;
  complexity?: "Low" | "Medium" | "High" | string;
  source?: "builtin" | "custom";
  editable?: boolean;
  usable?: boolean;
  validationErrors?: string[];
  onUseTemplate: () => void;
  onEdit?: () => void;
  onDelete?: () => void;
}

const PolicyTemplateCard: React.FC<PolicyTemplateCardProps> = ({
  title,
  description,
  icon: Icon,
  iconColor,
  iconBg,
  guardrails,
  tags,
  inherits,
  complexity,
  source,
  editable,
  usable = true,
  validationErrors = [],
  onUseTemplate,
  onEdit,
  onDelete,
}) => {
  const { t, i18n } = useTranslation();
  const language = i18n.resolvedLanguage ?? i18n.language;
  return (
    <Card className="h-full transition-shadow hover:shadow-md">
      <CardContent className="flex h-full flex-col">
        <div className="mb-4 flex items-start justify-between gap-2">
          <div className={`rounded-lg p-2 ${iconBg}`}>
            <Icon className={`size-6 ${iconColor}`} />
          </div>
          <div className="flex flex-wrap items-center justify-end gap-1.5">
            {source && (
              <Badge variant={source === "custom" ? "default" : "secondary"}>
                {source === "custom" ? t("policies.templates.sourceCustom") : t("policies.templates.sourceBuiltin")}
              </Badge>
            )}
            {complexity && (
              <Badge variant="outline">
                {t("policies.templates.complexity", {
                  level: localizePolicyTemplateComplexity(complexity, language),
                })}
              </Badge>
            )}
            {editable && onEdit && (
              <Button
                size="icon-sm"
                variant="ghost"
                aria-label={t("policies.templates.actions.edit")}
                title={t("policies.templates.actions.edit")}
                onClick={onEdit}
              >
                <Pencil />
              </Button>
            )}
            {editable && onDelete && (
              <Button
                size="icon-sm"
                variant="ghost"
                aria-label={t("policies.templates.actions.delete")}
                title={t("policies.templates.actions.delete")}
                onClick={onDelete}
              >
                <Trash2 />
              </Button>
            )}
          </div>
        </div>

        <h3 className="mb-2 text-base font-semibold">{title}</h3>
        <p className="mb-4 grow text-sm text-muted-foreground">{description}</p>

        {tags.length > 0 && (
          <div className="mb-4 flex flex-wrap gap-1.5">
            {tags.map((tag) => (
              <Badge key={tag} variant="secondary">
                {tag}
              </Badge>
            ))}
          </div>
        )}

        {inherits && (
          <div className="mb-4 text-xs">
            <span className="text-muted-foreground">{t("policies.templates.inheritsFrom")}</span>
            <span className="rounded-sm bg-muted px-2 py-0.5 font-medium">{inherits}</span>
          </div>
        )}

        <div className="mb-6">
          <span className="mb-2 block text-xs font-medium tracking-wider text-muted-foreground uppercase">
            {t("policies.templates.includedGuardrails")}
          </span>
          <div className="flex flex-wrap gap-2">
            {guardrails.map((g) => (
              <Badge key={g} variant="outline">
                {g}
              </Badge>
            ))}
          </div>
        </div>

        {validationErrors.length > 0 && (
          <p className="mb-3 text-xs text-destructive">{validationErrors.join(" ")}</p>
        )}
        <Button className="mt-auto w-full" onClick={onUseTemplate} disabled={!usable}>
          {usable ? t("policies.templates.useTemplate") : t("policies.templates.unavailable")}
        </Button>
      </CardContent>
    </Card>
  );
};

interface PolicyTemplatesProps {
  onUseTemplate: (templateData: PolicyTemplateCatalogItem) => void;
  onOpenAiSuggestion: () => void;
  onTemplatesLoaded?: (templates: any[]) => void;
  accessToken: string | null;
  canManageTemplates?: boolean;
  existingPolicies?: Policy[];
  availableGuardrails?: Guardrail[];
  refreshSignal?: number;
}

// Map icon names from JSON to actual icon components
const iconMap: Record<string, React.ComponentType<{ className?: string }>> = {
  ShieldCheckIcon: ShieldCheck,
  ShieldExclamationIcon: ShieldAlert,
  BeakerIcon: FlaskConical,
  CurrencyDollarIcon: CircleDollarSign,
  CheckCircleIcon: CheckCircle2,
};

interface PolicyTemplateSyncState {
  checked: boolean;
  disabled: boolean;
  hintKey: PolicyTemplateSyncHintKey;
}

type PolicyTemplateSyncHintKey =
  | "policies.templates.syncOnlineUnavailable"
  | "policies.templates.syncOnlineManagedByConfig"
  | "policies.templates.syncOnlineHint";

interface PolicyTemplateUiSettings {
  values?: Record<string, unknown>;
  source?: Record<string, unknown>;
}

const policyTemplateSyncHintKey = (
  hasSettings: boolean,
  available: boolean,
  managedByConfig: boolean,
): PolicyTemplateSyncHintKey => {
  if (!hasSettings || !available) {
    return "policies.templates.syncOnlineUnavailable";
  }
  if (managedByConfig) {
    return "policies.templates.syncOnlineManagedByConfig";
  }
  return "policies.templates.syncOnlineHint";
};

const derivePolicyTemplateSyncState = (
  uiSettings: PolicyTemplateUiSettings | undefined,
  canManage: boolean,
  pending: boolean,
): PolicyTemplateSyncState => {
  const values = uiSettings?.values;
  const source = uiSettings?.source;
  const available = values?.policy_templates_online_sync_available !== false;
  const managedByConfig = source?.sync_online_policy_templates === "config";
  const checked = available && values?.sync_online_policy_templates === true;
  const permissionDenied = !canManage || pending;
  const settingUnavailable = !uiSettings || !available || managedByConfig;
  const disabled = permissionDenied || settingUnavailable;
  const hintKey = policyTemplateSyncHintKey(Boolean(uiSettings), available, managedByConfig);

  return { checked, disabled, hintKey };
};

const PolicyTemplates: React.FC<PolicyTemplatesProps> = ({
  onUseTemplate,
  onOpenAiSuggestion,
  onTemplatesLoaded,
  accessToken,
  canManageTemplates = false,
  existingPolicies = [],
  availableGuardrails = [],
  refreshSignal = 0,
}) => {
  const term = useTerminology();
  const { t, i18n } = useTranslation();
  const language = i18n.resolvedLanguage ?? i18n.language;
  const [templates, setTemplates] = useState<PolicyTemplateCatalogItem[]>([]);
  const [isLoading, setIsLoading] = useState(false);
  const [selectedTags, setSelectedTags] = useState<Set<string>>(new Set());
  const [isTemplateModalOpen, setIsTemplateModalOpen] = useState(false);
  const [editingTemplate, setEditingTemplate] = useState<PolicyTemplateCatalogItem | null>(null);
  const [templateToDelete, setTemplateToDelete] = useState<PolicyTemplateCatalogItem | null>(null);
  const [isDeletingTemplate, setIsDeletingTemplate] = useState(false);
  const [refreshKey, setRefreshKey] = useState(0);
  const { data: uiSettings, isLoading: isSettingsLoading } = useUISettings();
  const updateUiSettingsMutation = useUpdateUISettings(accessToken ?? "");
  const syncState = derivePolicyTemplateSyncState(
    uiSettings,
    canManageTemplates,
    updateUiSettingsMutation.isPending,
  );

  // Compute all unique tags with counts
  const tagCounts = useMemo(() => {
    const counts: Record<string, number> = {};
    templates.forEach((t) => {
      const tags: string[] = t.tags || [];
      tags.forEach((tag: string) => {
        counts[tag] = (counts[tag] || 0) + 1;
      });
    });
    // Sort alphabetically
    return Object.entries(counts).sort(([a], [b]) => a.localeCompare(b));
  }, [templates]);
  const knownTags = useMemo(() => tagCounts.map(([tag]) => tag), [tagCounts]);

  // Filter templates: show templates that have ALL selected tags (AND logic)
  const filteredTemplates = useMemo(() => {
    if (selectedTags.size === 0) return templates;
    return templates.filter((t) => {
      const tags: string[] = t.tags || [];
      return Array.from(selectedTags).every((selectedTag) => tags.includes(selectedTag));
    });
  }, [templates, selectedTags]);

  const handleTagToggle = (tag: string) => {
    setSelectedTags((prev) => {
      const next = new Set(prev);
      if (next.has(tag)) {
        next.delete(tag);
      } else {
        next.add(tag);
      }
      return next;
    });
  };

  const handleClearAll = () => {
    setSelectedTags(new Set());
  };

  useEffect(() => {
    if (isSettingsLoading || !accessToken) return;

    const fetchTemplates = async () => {
      setIsLoading(true);
      try {
        const data = await getPolicyTemplates(accessToken);
        setTemplates(data);
        onTemplatesLoaded?.(data);
      } catch (error) {
        console.error("Error fetching policy templates:", error);
        toast.error(t("policies.templates.fetchFailed"));
      } finally {
        setIsLoading(false);
      }
    };

    fetchTemplates();
  }, [accessToken, isSettingsLoading, onTemplatesLoaded, refreshKey, refreshSignal, syncState.checked, t]);

  const handleSyncOnlineChange = (checked: boolean) => {
    updateUiSettingsMutation.mutate(
      { sync_online_policy_templates: checked },
      {
        onSuccess: () => {
          toast.success(
            checked ? t("policies.templates.syncOnlineEnabled") : t("policies.templates.syncOnlineDisabled"),
          );
        },
        onError: (error) => {
          toast.error(error instanceof Error ? error.message : t("policies.templates.syncOnlineFailed"));
        },
      },
    );
  };

  const handleCreateTemplate = () => {
    setEditingTemplate(null);
    setIsTemplateModalOpen(true);
  };

  const handleEditTemplate = (template: PolicyTemplateCatalogItem) => {
    setEditingTemplate(template);
    setIsTemplateModalOpen(true);
  };

  const handleDeleteTemplate = async () => {
    if (!accessToken || !templateToDelete?.id.startsWith("custom:")) return;
    setIsDeletingTemplate(true);
    try {
      await deletePolicyTemplate(accessToken, templateToDelete.id.slice("custom:".length));
      toast.success(t("policies.templates.actions.deleted"));
      setTemplateToDelete(null);
      setRefreshKey((key) => key + 1);
    } catch (error) {
      toast.error(error instanceof Error ? error.message : t("policies.templates.actions.deleteFailed"));
    } finally {
      setIsDeletingTemplate(false);
    }
  };

  if ((isLoading || isSettingsLoading) && templates.length === 0) {
    return (
      <div className="grid grid-cols-1 gap-6 py-20 md:grid-cols-2 xl:grid-cols-3">
        <Skeleton className="h-72 w-full" />
        <Skeleton className="h-72 w-full" />
        <Skeleton className="h-72 w-full" />
      </div>
    );
  }

  return (
    <div className="space-y-6">
      <div className="flex justify-between items-end">
        <div>
          <h2 className="text-lg font-medium">{t("policies.templates.title")}</h2>
          <p className="mt-1 text-sm text-muted-foreground">{t("policies.templates.description")}</p>
        </div>
        <div className="flex items-center gap-4">
          {canManageTemplates && (
            <Button onClick={handleCreateTemplate}>
              <Plus />
              {t("policies.templates.createTemplate")}
            </Button>
          )}
          <div className="flex items-center gap-2" title={t(syncState.hintKey)}>
            <Switch
              id="sync-online-policy-templates"
              checked={syncState.checked}
              disabled={syncState.disabled}
              onCheckedChange={handleSyncOnlineChange}
            />
            <label htmlFor="sync-online-policy-templates" className="text-sm font-medium">
              {t("policies.templates.syncOnline")}
            </label>
          </div>
          <Button variant="outline" onClick={onOpenAiSuggestion}>
            <svg className="w-4 h-4" viewBox="0 0 16 16" fill="currentColor">
              <path d="M8 1l1.5 3.5L13 6l-3.5 1.5L8 11 6.5 7.5 3 6l3.5-1.5L8 1zm4 7l.75 1.75L14.5 10.5l-1.75.75L12 13l-.75-1.75L9.5 10.5l1.75-.75L12 8zM4 9l.75 1.75L6.5 11.5l-1.75.75L4 14l-.75-1.75L1.5 11.5l1.75-.75L4 9z" />
            </svg>
            {term(t("policies.templates.aiButton"))}
          </Button>
        </div>
      </div>

      <div className="flex gap-6">
        {/* Left sidebar - tag filters */}
        {tagCounts.length > 0 && (
          <div className="w-52 shrink-0">
            <div className="sticky top-4">
              <div className="flex items-center justify-between mb-3">
                <span className="text-sm font-semibold">{t("policies.templates.categories")}</span>
                {selectedTags.size > 0 && (
                  <button onClick={handleClearAll} className="text-xs text-primary hover:underline">
                    {t("policies.templates.clearAll")}
                  </button>
                )}
              </div>
              <div className="space-y-1">
                {tagCounts.map(([tag, count]) => (
                  <label
                    key={tag}
                    className={`flex items-center justify-between px-2 py-1.5 rounded-md cursor-pointer transition-colors ${
                      selectedTags.has(tag) ? "bg-accent" : "hover:bg-muted"
                    }`}
                  >
                    <div className="flex items-center gap-2">
                      <Checkbox checked={selectedTags.has(tag)} onCheckedChange={() => handleTagToggle(tag)} />
                      <span className="text-sm">{localizePolicyTemplateTag(tag, language)}</span>
                    </div>
                    <span className="text-xs font-medium text-muted-foreground">{count}</span>
                  </label>
                ))}
              </div>
            </div>
          </div>
        )}

        {/* Right content - template cards */}
        <div className="flex-1">
          {selectedTags.size > 0 && (
            <div className="mb-4 text-sm text-muted-foreground">
              {t("policies.templates.showing", { shown: filteredTemplates.length, total: templates.length })}
            </div>
          )}
          <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-6">
            {filteredTemplates.map((template, index) => {
              const localizedTemplate = localizePolicyTemplate(template, language);
              return (
                <PolicyTemplateCard
                  key={template.id || index}
                  title={localizedTemplate.title}
                  description={localizedTemplate.description}
                  icon={iconMap[template.icon ?? ""] || ShieldCheck}
                  iconColor={template.iconColor || "text-primary"}
                  iconBg={template.iconBg || "bg-primary/10"}
                  guardrails={template.guardrails}
                  tags={(template.tags || []).map((tag: string) => localizePolicyTemplateTag(tag, language))}
                  inherits={template.inherits}
                  complexity={template.complexity}
                  source={template.source}
                  editable={canManageTemplates && template.editable === true}
                  usable={template.usable !== false}
                  validationErrors={template.validation_errors}
                  onUseTemplate={() => onUseTemplate(template)}
                  onEdit={() => handleEditTemplate(template)}
                  onDelete={() => setTemplateToDelete(template)}
                />
              );
            })}
          </div>

          {filteredTemplates.length === 0 && (
            <div className="py-12 text-center text-muted-foreground">
              <p>{t("policies.templates.noMatch")}</p>
              <button onClick={handleClearAll} className="mt-2 text-sm text-primary hover:underline">
                {t("policies.templates.clearFilters")}
              </button>
            </div>
          )}
        </div>
      </div>

      {isTemplateModalOpen && (
        <PolicyTemplateFormModal
          visible
          template={editingTemplate}
          existingPolicies={existingPolicies}
          availableGuardrails={availableGuardrails}
          knownTags={knownTags}
          accessToken={accessToken}
          onClose={() => {
            setIsTemplateModalOpen(false);
            setEditingTemplate(null);
          }}
          onSuccess={() => setRefreshKey((key) => key + 1)}
        />
      )}

      <DeleteResourceModal
        isOpen={templateToDelete !== null}
        title={t("policies.templates.actions.deleteTitle")}
        message={t("policies.templates.actions.deleteMessage")}
        resourceInformation={[
          {
            label: t("policies.templateForm.fields.name"),
            value: templateToDelete?.title,
          },
        ]}
        onCancel={() => setTemplateToDelete(null)}
        onOk={handleDeleteTemplate}
        confirmLoading={isDeletingTemplate}
      />
    </div>
  );
};

export default PolicyTemplates;
