import { Field, FieldLabel } from "@/components/ui/field";
import { SimpleTooltip } from "@/components/ui/tooltip";
import { Switch } from "@/components/ui/switch";
import { Info } from "lucide-react";
import React from "react";
import { useTranslation } from "react-i18next";
import { BudgetNoticeThresholdsEditor, BudgetNoticeThresholdsList } from "./BudgetNoticeThresholdsEditor";
import {
  BUDGET_NOTICE_DEFAULT_PREFIX_TEMPLATE,
  type BudgetNoticeThreshold,
  type BudgetNoticeThresholdRow,
} from "./budgetNoticeThresholds";

interface KeyBudgetNoticeFieldProps {
  readonly className?: string;
  readonly hasTeam: boolean;
  readonly inheritTeamDefault: boolean;
  readonly onInheritTeamDefaultChange: (value: boolean) => void;
  readonly teamThresholds: readonly BudgetNoticeThreshold[];
  readonly prefixTemplate?: string;
  readonly customThresholds: readonly BudgetNoticeThresholdRow[];
  readonly onCustomThresholdsChange: (value: BudgetNoticeThresholdRow[]) => void;
}

export function KeyBudgetNoticeField({
  className,
  hasTeam,
  inheritTeamDefault,
  onInheritTeamDefaultChange,
  teamThresholds,
  prefixTemplate = BUDGET_NOTICE_DEFAULT_PREFIX_TEMPLATE,
  customThresholds,
  onCustomThresholdsChange,
}: KeyBudgetNoticeFieldProps) {
  const { t } = useTranslation();
  const inheritFieldId = React.useId();
  const showInheritedDefaults = hasTeam && inheritTeamDefault;

  return (
    <Field className={className}>
      <FieldLabel>
        <span>
          {t("apiKeys.budgetNotice.title")}{" "}
          <SimpleTooltip content={t("apiKeys.budgetNotice.hint")}>
            <Info className="ml-1 inline size-3.5 align-text-bottom" />
          </SimpleTooltip>
        </span>
      </FieldLabel>
      <div className="space-y-3 rounded-md border p-3">
        {hasTeam && (
          <div className="flex items-start justify-between gap-4">
            <div>
              <label htmlFor={inheritFieldId} className="text-sm font-medium">
                {t("apiKeys.budgetNotice.inheritLabel")}
              </label>
              <p className="mt-1 text-xs text-muted-foreground">{t("apiKeys.budgetNotice.inheritHint")}</p>
            </div>
            <Switch id={inheritFieldId} checked={inheritTeamDefault} onCheckedChange={onInheritTeamDefaultChange} />
          </div>
        )}
        {showInheritedDefaults ? (
          <div className="space-y-1">
            <div className="text-sm font-medium">{t("apiKeys.budgetNotice.teamDefaults")}</div>
            {teamThresholds.length > 0 ? (
              <BudgetNoticeThresholdsList thresholds={teamThresholds} prefixTemplate={prefixTemplate} />
            ) : (
              <p className="text-sm text-muted-foreground">{t("apiKeys.budgetNotice.teamDefaultMissing")}</p>
            )}
          </div>
        ) : (
          <div className="space-y-2">
            <div className="text-sm font-medium">
              {hasTeam ? t("apiKeys.budgetNotice.customThresholds") : t("apiKeys.budgetNotice.thresholdsLabel")}
            </div>
            <BudgetNoticeThresholdsEditor
              value={customThresholds}
              onChange={onCustomThresholdsChange}
              prefixTemplate={prefixTemplate}
            />
            <p className="text-xs text-muted-foreground">{t("apiKeys.budgetNotice.customHint")}</p>
          </div>
        )}
      </div>
    </Field>
  );
}
