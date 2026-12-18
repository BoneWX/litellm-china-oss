import { Button } from "@/components/ui/button";
import { InputGroup, InputGroupAddon, InputGroupInput, InputGroupText } from "@/components/ui/input-group";
import { CURRENCY_SYMBOL } from "@/utils/currency";
import { CircleMinus, Plus } from "lucide-react";
import React from "react";
import { useTranslation } from "react-i18next";
import { type BudgetNoticeThresholdRow, MAX_BUDGET_NOTICE_THRESHOLDS } from "./budgetNoticeThresholds";

interface BudgetNoticeThresholdsEditorProps {
  readonly value: readonly BudgetNoticeThresholdRow[];
  readonly onChange: (value: BudgetNoticeThresholdRow[]) => void;
}

const formatThreshold = (threshold: number): string =>
  `${CURRENCY_SYMBOL}${threshold.toLocaleString("en-US", {
    maximumFractionDigits: 2,
  })}`;

export function BudgetNoticeThresholdsList({ thresholds }: { readonly thresholds: readonly number[] }) {
  const { t } = useTranslation();
  if (thresholds.length === 0) {
    return <span className="text-sm text-muted-foreground">{t("apiKeys.budgetNotice.notEnabled")}</span>;
  }
  return (
    <span className="text-sm">
      {thresholds.map((threshold, index) => (
        <React.Fragment key={threshold}>
          {index > 0 ? t("apiKeys.budgetNotice.listSeparator") : ""}
          {formatThreshold(threshold)}
        </React.Fragment>
      ))}
    </span>
  );
}

export function BudgetNoticeThresholdsEditor({ value, onChange }: BudgetNoticeThresholdsEditorProps) {
  const { t } = useTranslation();
  const atLimit = value.length >= MAX_BUDGET_NOTICE_THRESHOLDS;

  const addThreshold = () => {
    if (!atLimit) onChange([...value, null]);
  };

  const removeThreshold = (index: number) => {
    onChange(value.filter((_, currentIndex) => currentIndex !== index));
  };

  const updateThreshold = (index: number, rawValue: string) => {
    const parsed = rawValue === "" ? null : Number(rawValue);
    onChange(
      value.map((row, currentIndex) => {
        if (currentIndex !== index) return row;
        return Number.isFinite(parsed) ? parsed : null;
      }),
    );
  };

  return (
    <div className="space-y-2">
      {value.map((threshold, index) => (
        <div key={index} className="flex items-center gap-2">
          <InputGroup className="w-48">
            <InputGroupAddon>
              <InputGroupText>{CURRENCY_SYMBOL}</InputGroupText>
            </InputGroupAddon>
            <InputGroupInput
              type="number"
              step={0.01}
              min={0.01}
              value={threshold ?? ""}
              aria-label={t("apiKeys.budgetNotice.amountAriaLabel", { index: index + 1 })}
              placeholder={t("apiKeys.budgetNotice.amountPlaceholder")}
              onChange={(event) => updateThreshold(index, event.target.value)}
              onBlur={(event) => {
                const typed = event.target.valueAsNumber;
                if (!Number.isNaN(typed)) {
                  updateThreshold(index, String(Number(typed.toFixed(2))));
                }
              }}
            />
          </InputGroup>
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
      ))}
      <Button type="button" variant="outline" size="sm" disabled={atLimit} onClick={addThreshold}>
        <Plus className="size-4" />
        {t("apiKeys.budgetNotice.addThreshold")}
      </Button>
      <div className="text-xs text-muted-foreground">
        {atLimit
          ? t("apiKeys.budgetNotice.limitReached", { count: MAX_BUDGET_NOTICE_THRESHOLDS })
          : t("apiKeys.budgetNotice.limitHint", { count: MAX_BUDGET_NOTICE_THRESHOLDS })}
      </div>
    </div>
  );
}
