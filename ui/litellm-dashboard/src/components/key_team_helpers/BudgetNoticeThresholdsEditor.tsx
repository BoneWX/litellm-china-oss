import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { InputGroup, InputGroupAddon, InputGroupInput, InputGroupText } from "@/components/ui/input-group";
import { CURRENCY_SYMBOL } from "@/utils/currency";
import { CircleMinus, Plus } from "lucide-react";
import React from "react";
import { useTranslation } from "react-i18next";
import {
  BUDGET_NOTICE_EVENT_CODE,
  type BudgetNoticeThreshold,
  type BudgetNoticeThresholdRow,
  MAX_BUDGET_NOTICE_CONTENT_LENGTH,
  MAX_BUDGET_NOTICE_THRESHOLDS,
  normalizeBudgetNoticeContent,
  sanitizeBudgetNoticeContentInput,
} from "./budgetNoticeThresholds";

interface BudgetNoticeThresholdsEditorProps {
  readonly value: readonly BudgetNoticeThresholdRow[];
  readonly onChange: (value: BudgetNoticeThresholdRow[]) => void;
}

const formatThresholdAmount = (threshold: number): string =>
  threshold.toLocaleString("en-US", {
    maximumFractionDigits: 2,
  });

const formatThreshold = (threshold: number): string => `${CURRENCY_SYMBOL}${formatThresholdAmount(threshold)}`;

const thresholdFromRow = (row: BudgetNoticeThresholdRow): number | null => {
  if (row.amount === null || row.amount === undefined || row.amount === "") return null;
  const parsed = typeof row.amount === "number" ? row.amount : Number(row.amount);
  return Number.isFinite(parsed) && parsed > 0 ? parsed : null;
};

export function BudgetNoticeThresholdsList({ thresholds }: { readonly thresholds: readonly BudgetNoticeThreshold[] }) {
  const { t } = useTranslation();
  if (thresholds.length === 0) {
    return <span className="text-sm text-muted-foreground">{t("apiKeys.budgetNotice.notEnabled")}</span>;
  }
  return (
    <div className="space-y-1 text-sm">
      {thresholds.map((threshold) => {
        const amount = formatThresholdAmount(threshold.amount);
        return (
          <div key={threshold.amount}>
            {threshold.content
              ? t("apiKeys.budgetNotice.previewWithContent", { threshold: amount, content: threshold.content })
              : t("apiKeys.budgetNotice.previewPrefix", { threshold: amount })}
          </div>
        );
      })}
    </div>
  );
}

export function BudgetNoticeThresholdsEditor({ value, onChange }: BudgetNoticeThresholdsEditorProps) {
  const { t } = useTranslation();
  const fieldId = React.useId();
  const atLimit = value.length >= MAX_BUDGET_NOTICE_THRESHOLDS;

  const addThreshold = () => {
    if (!atLimit) onChange([...value, { amount: null, content: "" }]);
  };

  const removeThreshold = (index: number) => {
    onChange(value.filter((_, currentIndex) => currentIndex !== index));
  };

  const updateAmount = (index: number, rawValue: string) => {
    onChange(
      value.map((row, currentIndex) =>
        currentIndex === index ? { ...row, amount: rawValue === "" ? null : rawValue } : row,
      ),
    );
  };

  const updateContent = (index: number, content: string) => {
    onChange(value.map((row, currentIndex) => (currentIndex === index ? { ...row, content } : row)));
  };

  const previewText = (amount: string | null, content: string): string => {
    if (amount === null) return t("apiKeys.budgetNotice.previewIncomplete");
    const normalizedContent = normalizeBudgetNoticeContent(content);
    if (normalizedContent) {
      return t("apiKeys.budgetNotice.previewWithContent", {
        threshold: amount,
        content: normalizedContent,
      });
    }
    return t("apiKeys.budgetNotice.previewPrefix", { threshold: amount });
  };

  return (
    <div className="space-y-3">
      {value.map((row, index) => {
        const amount = thresholdFromRow(row);
        const amountLabel = t("apiKeys.budgetNotice.amountAriaLabel", { index: index + 1 });
        const contentLabel = t("apiKeys.budgetNotice.contentAriaLabel", { index: index + 1 });
        const codeLabel = t("apiKeys.budgetNotice.eventCodeAriaLabel", { index: index + 1 });
        const previewAmount = amount === null ? null : formatThresholdAmount(amount);

        return (
          <div key={index} className="space-y-3 rounded-md border p-3">
            <div className="grid gap-3 md:grid-cols-[10rem_7rem_minmax(0,1fr)_auto] md:items-end">
              <div className="space-y-1">
                <label htmlFor={`${fieldId}-amount-${index}`} className="text-xs font-medium text-muted-foreground">
                  {t("apiKeys.budgetNotice.amountLabel")}
                </label>
                <InputGroup>
                  <InputGroupAddon>
                    <InputGroupText>{CURRENCY_SYMBOL}</InputGroupText>
                  </InputGroupAddon>
                  <InputGroupInput
                    id={`${fieldId}-amount-${index}`}
                    type="number"
                    step={0.01}
                    min={0.01}
                    value={row.amount ?? ""}
                    aria-label={amountLabel}
                    placeholder={t("apiKeys.budgetNotice.amountPlaceholder")}
                    onChange={(event) => updateAmount(index, event.target.value)}
                    onBlur={(event) => {
                      const typed = event.target.valueAsNumber;
                      if (!Number.isNaN(typed)) {
                        updateAmount(index, String(Number(typed.toFixed(2))));
                      }
                    }}
                  />
                </InputGroup>
              </div>
              <div className="space-y-1">
                <label htmlFor={`${fieldId}-code-${index}`} className="text-xs font-medium text-muted-foreground">
                  {t("apiKeys.budgetNotice.eventCodeLabel")}
                </label>
                <Input
                  id={`${fieldId}-code-${index}`}
                  value={BUDGET_NOTICE_EVENT_CODE}
                  readOnly
                  aria-label={codeLabel}
                  className="bg-muted font-mono text-muted-foreground"
                />
              </div>
              <div className="space-y-1">
                <label htmlFor={`${fieldId}-content-${index}`} className="text-xs font-medium text-muted-foreground">
                  {t("apiKeys.budgetNotice.contentLabel")}
                </label>
                <Input
                  id={`${fieldId}-content-${index}`}
                  value={row.content}
                  maxLength={MAX_BUDGET_NOTICE_CONTENT_LENGTH}
                  aria-label={contentLabel}
                  placeholder={t("apiKeys.budgetNotice.contentPlaceholder")}
                  onChange={(event) => updateContent(index, sanitizeBudgetNoticeContentInput(event.target.value))}
                />
              </div>
              <Button
                type="button"
                variant="ghost"
                size="icon"
                aria-label={t("apiKeys.budgetNotice.removeThreshold", { index: index + 1 })}
                className="text-destructive hover:text-destructive/80"
                onClick={() => removeThreshold(index)}
              >
                <CircleMinus className="size-4" />
              </Button>
            </div>
            <div className="text-xs text-muted-foreground">
              <span className="font-medium">{t("apiKeys.budgetNotice.previewLabel")} </span>
              {previewText(previewAmount, row.content)}
            </div>
          </div>
        );
      })}
      <Button type="button" variant="outline" size="sm" disabled={atLimit} onClick={addThreshold}>
        <Plus className="size-4" />
        {t("apiKeys.budgetNotice.addThreshold")}
      </Button>
      <div className="text-xs text-muted-foreground">
        {atLimit
          ? t("apiKeys.budgetNotice.limitReached", { count: MAX_BUDGET_NOTICE_THRESHOLDS })
          : t("apiKeys.budgetNotice.limitHint", { count: MAX_BUDGET_NOTICE_THRESHOLDS })}
        {" · "}
        {t("apiKeys.budgetNotice.contentLimitHint", { count: MAX_BUDGET_NOTICE_CONTENT_LENGTH })}
      </div>
    </div>
  );
}
