"use client";

import { useMemo, useState } from "react";
import { useTranslation } from "react-i18next";

import { AreaChart, BarChart, CustomLegend } from "@/components/shared/charts";
import AdvancedDatePicker from "@/components/shared/advanced_date_picker";
import SavingsTiles from "@/components/shared/SavingsTiles";
import { Card, CardAction, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Tabs, TabsList, TabsTrigger } from "@/components/ui/tabs";
import {
  formatRangeLabel,
  localIsoDay,
  MAX_POINTS_WITH_DOTS,
  SAVINGS_COLORS,
  SavingsAccumulation,
  SavingsPoint,
  savingsSeriesOf,
  shortDate,
  toCumulative,
  usd,
  withStartAnchor,
} from "@/app/(dashboard)/cost-optimization/_components/costOptimizationUtils";
import {
  useScopedDailyActivityRange,
  type ActivityDateRange,
  type ScopedActivityInput,
} from "@/app/(dashboard)/cost-optimization/_components/useDailyActivityRange";

interface ScopedSavingsTabProps {
  accessToken: string | null;
  scope: ScopedActivityInput;
  activity: ActivityDateRange;
  entityType: "key" | "user";
  scopeNote?: string;
}

const ScopedSavingsTab = ({ accessToken, scope, activity, entityType, scopeNote }: ScopedSavingsTabProps) => {
  const { t, i18n } = useTranslation();
  const { dateValue, onDateChange, results, loading, failed } = useScopedDailyActivityRange(
    accessToken,
    scope,
    activity,
  );
  const startTime = dateValue.from;
  const endTime = dateValue.to;

  const [accumulation, setAccumulation] = useState<SavingsAccumulation>("cumulative");

  const perInterval = useMemo<SavingsPoint[]>(() => savingsSeriesOf(results, i18n.language), [results, i18n.language]);

  const overTime = useMemo(() => {
    if (accumulation !== "cumulative") return perInterval;
    const startLabel = startTime ? shortDate(localIsoDay(startTime), i18n.language) : "";
    return withStartAnchor(toCumulative(perInterval), startLabel);
  }, [accumulation, i18n.language, perInterval, startTime]);

  const intervalLabel = t("costOptimization.usage.perDay");
  const rangeLabel = formatRangeLabel(startTime, endTime, i18n.language);
  const savingsSubtitle = [
    accumulation === "cumulative"
      ? t("costOptimization.usage.runningTotalByDriver")
      : t("costOptimization.usage.recordedEstimatePerDay"),
    rangeLabel && `${rangeLabel} (UTC)`,
  ]
    .filter(Boolean)
    .join(" · ");

  const seriesLabels = useMemo(
    () => ({
      Compression: t("costOptimization.usage.series.compression"),
      "Prompt caching": t("costOptimization.usage.series.promptCaching"),
      "Auto-router": t("costOptimization.usage.series.autoRouter"),
    }),
    [t],
  );
  const chartCategories = [seriesLabels.Compression, seriesLabels["Prompt caching"], seriesLabels["Auto-router"]];
  const chartPoints = useMemo(
    () =>
      overTime.map((point) => ({
        date: point.date,
        [seriesLabels.Compression]: point.Compression,
        [seriesLabels["Prompt caching"]]: point["Prompt caching"],
        [seriesLabels["Auto-router"]]: point["Auto-router"],
      })),
    [overTime, seriesLabels],
  );

  const isLoading = loading;
  const unavailable = failed;
  const showResults = !isLoading && !unavailable;
  const hasRows = results.length > 0;
  const showEmpty = !unavailable && (isLoading || !hasRows);
  const showChart = showResults && hasRows;
  const noUsageMessage =
    entityType === "key" ? t("costOptimization.usage.noUsageKey") : t("costOptimization.usage.noUsageUser");
  const emptyMessage = isLoading ? t("costOptimization.usage.loadingSavings") : noUsageMessage;
  const chartProps = {
    data: chartPoints,
    index: "date",
    categories: chartCategories,
    colors: SAVINGS_COLORS,
    valueFormatter: usd,
    showLegend: false,
  };

  return (
    <div className="w-full space-y-6">
      <div className="flex flex-wrap items-center justify-end gap-4">
        <span className="text-sm text-muted-foreground">{t("costOptimization.page.utcDayBuckets")}</span>
        <AdvancedDatePicker
          value={dateValue}
          onValueChange={onDateChange}
          label={t("costOptimization.page.selectUtcDateRange")}
          showTimeRange={false}
          dateMode="utc"
        />
      </div>

      {scopeNote && (
        <p className="text-sm text-muted-foreground" data-testid={`${entityType}-savings-scope-note`}>
          {scopeNote}
        </p>
      )}

      {unavailable && (
        <p role="alert" className="text-sm text-muted-foreground">
          {t("costOptimization.usage.savingsUnavailable")}
        </p>
      )}
      {showResults && <SavingsTiles results={results} isLoading={false} />}

      <Card>
        <CardHeader>
          <CardTitle>{t("costOptimization.usage.savingsTitle")}</CardTitle>
          <CardDescription>{savingsSubtitle}</CardDescription>
          <CardAction className="flex flex-wrap items-center justify-end gap-x-4 gap-y-2">
            <CustomLegend categories={chartCategories} colors={SAVINGS_COLORS} />
            <Tabs value={accumulation} onValueChange={(value) => setAccumulation(value as SavingsAccumulation)}>
              <TabsList>
                <TabsTrigger value="cumulative">{t("costOptimization.usage.cumulative")}</TabsTrigger>
                <TabsTrigger value="per-interval">{intervalLabel}</TabsTrigger>
              </TabsList>
            </Tabs>
          </CardAction>
        </CardHeader>
        <CardContent>
          {showEmpty && (
            <p className="py-12 text-center text-sm text-muted-foreground" data-testid={`${entityType}-savings-empty`}>
              {emptyMessage}
            </p>
          )}
          {showChart &&
            (accumulation === "cumulative" ? (
              <AreaChart {...chartProps} showDots={overTime.length <= MAX_POINTS_WITH_DOTS} />
            ) : (
              <BarChart {...chartProps} />
            ))}
        </CardContent>
      </Card>
    </div>
  );
};

export default ScopedSavingsTab;
