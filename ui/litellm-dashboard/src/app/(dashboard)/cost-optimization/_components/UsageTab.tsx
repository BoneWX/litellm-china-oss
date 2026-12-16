"use client";

import React, { useEffect, useMemo, useState } from "react";

import { AreaChart, BarChart, CustomLegend, SEQUENTIAL_COLOR_RAMP } from "@/components/shared/charts";
import { Button } from "@/components/ui/button";
import { Card, CardAction, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Tabs, TabsList, TabsTrigger } from "@/components/ui/tabs";
import useCan from "@/app/(dashboard)/hooks/useCan";
import { getToolSpend, ToolSpendResponse } from "@/components/networking";
import {
  benchmarksWindow as activityWindow,
  buildDailyToolSeries,
  formatRangeLabel,
  localIsoDay,
  MAX_POINTS_WITH_DOTS,
  SAVINGS_COLORS,
  SAVINGS_DRIVERS,
  SAVINGS_SERIES,
  SavingsAccumulation,
  SavingsPoint,
  savingsSeriesOf,
  shortDate,
  sumOverDays,
  toCumulative,
  topToolsBySpend,
  usd,
  withStartAnchor,
} from "./costOptimizationUtils";
import SavingsTiles from "@/components/shared/SavingsTiles";
import { DailyActivityRange } from "./useDailyActivityRange";

interface UsageTabProps {
  accessToken: string | null;
  activity: DailyActivityRange;
}

const EMPTY_TOOL_SPEND: ToolSpendResponse = {
  by_tool: [],
  daily: [],
  start_date: null,
  end_date: null,
};

interface ToolSpendLoadState {
  key: string;
  data: ToolSpendResponse;
  failed: boolean;
}

type DriverEstimate = {
  driver: string;
  spend: number;
  color: (typeof SAVINGS_DRIVERS)[number]["color"];
};

interface ToolSpendQuery {
  data: ToolSpendResponse | null;
  loading: boolean;
  failed: boolean;
  retry: () => void;
}

const useToolSpend = (
  enabled: boolean,
  accessToken: string | null,
  startTime: Date | null,
  endTime: Date | null,
): ToolSpendQuery => {
  const rangeWindow = startTime && endTime ? activityWindow({ from: startTime, to: endTime }, new Date()) : {};
  const startDate = rangeWindow.start_date;
  const endDate = rangeWindow.end_date;
  const rangeKey = startDate && endDate ? `${startDate}|${endDate}` : "";
  const [attempt, setAttempt] = useState(0);
  const [state, setState] = useState<ToolSpendLoadState | null>(null);

  useEffect(() => {
    if (!enabled) return;
    if (accessToken === null || !startDate || !endDate) return;
    let cancelled = false;
    getToolSpend(accessToken, startDate, endDate)
      .then((data) => {
        if (!cancelled) setState({ key: rangeKey, data, failed: false });
      })
      .catch(() => {
        if (!cancelled) setState({ key: rangeKey, data: EMPTY_TOOL_SPEND, failed: true });
      });
    return () => {
      cancelled = true;
    };
  }, [enabled, accessToken, startDate, endDate, rangeKey, attempt]);

  const current = state?.key === rangeKey ? state : null;
  return {
    data: current?.data ?? null,
    loading: enabled && current === null,
    failed: current?.failed ?? false,
    retry: () => {
      setState(null);
      setAttempt((value) => value + 1);
    },
  };
};

const ToolSpendEmptyState: React.FC<{ loading: boolean; failed: boolean; onRetry: () => void }> = ({
  loading,
  failed,
  onRetry,
}) => {
  if (failed) {
    return (
      <div role="alert" className="flex items-center justify-center gap-3 py-8 text-sm">
        <p>Could not load tool spend.</p>
        <Button variant="outline" size="sm" onClick={onRetry}>
          Retry
        </Button>
      </div>
    );
  }
  return (
    <p className="py-8 text-center text-sm text-muted-foreground">
      {loading ? "Loading..." : "No tool usage in this range."}
    </p>
  );
};

const UsageTab: React.FC<UsageTabProps> = ({ accessToken, activity }) => {
  const { dateValue, results, loading } = activity;

  const startTime = dateValue.from ?? null;
  const endTime = dateValue.to ?? null;

  const canViewProxyWideCostData = useCan("viewProxyWideCostData");
  const hasToolSpendScope = accessToken !== null && startTime !== null && endTime !== null;
  const toolSpendEnabled = canViewProxyWideCostData && hasToolSpendScope;
  const {
    data: toolSpend,
    loading: toolSpendLoading,
    failed: toolSpendFailed,
    retry: retryToolSpend,
  } = useToolSpend(toolSpendEnabled, accessToken, startTime, endTime);

  const [accumulation, setAccumulation] = useState<SavingsAccumulation>("cumulative");

  const perInterval = useMemo<SavingsPoint[]>(() => savingsSeriesOf(results), [results]);

  // Cumulative anchors on a synthetic $0 point at the range start so a short
  // range (down to a single day) rises from zero instead of floating as one dot.
  const overTime = useMemo(() => {
    if (accumulation !== "cumulative") return perInterval;
    const startLabel = startTime ? shortDate(localIsoDay(startTime)) : "";
    return withStartAnchor(toCumulative(perInterval), startLabel);
  }, [accumulation, perInterval, startTime]);

  const intervalLabel = "Per day";
  const rangeLabel = formatRangeLabel(startTime ?? undefined, endTime ?? undefined);
  const savingsSubtitle = [
    accumulation === "cumulative" ? "Running total by driver" : `Recorded estimate ${intervalLabel.toLowerCase()}`,
    rangeLabel && `${rangeLabel} (UTC)`,
  ]
    .filter(Boolean)
    .join(" \u00b7 ");

  const byDriver = useMemo<DriverEstimate[]>(
    () =>
      SAVINGS_DRIVERS.map(({ name, color, of }) => ({
        driver: name,
        color,
        spend: sumOverDays(results, of),
      })).filter((d) => d.spend !== 0),
    [results],
  );

  const topTools = useMemo(() => topToolsBySpend(toolSpend?.by_tool ?? []), [toolSpend]);
  const topToolNames = useMemo(() => topTools.map((t) => t.tool_name), [topTools]);
  const topToolsChart = useMemo<Record<string, string | number>[]>(
    () => topTools.map((t) => ({ tool_name: t.tool_name, spend: t.spend })),
    [topTools],
  );
  const dailyToolSeries = useMemo(
    () =>
      buildDailyToolSeries(toolSpend?.daily ?? [], topToolNames).map((point) => ({
        ...point,
        date: shortDate(String(point.date)),
      })),
    [toolSpend, topToolNames],
  );
  const toolColors = useMemo(() => SEQUENTIAL_COLOR_RAMP.slice(0, Math.max(topToolNames.length, 1)), [topToolNames]);

  return (
    <div className="w-full space-y-6">
      <SavingsTiles results={results} isLoading={loading} />

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-3">
        <Card className="lg:col-span-2">
          {/* CardHeader's own slots rather than hand-rolled rows: the action column is
              sized to its content and the title column takes the rest, so the subtitle
              never competes with the controls for width and neither moves when it grows.
              The controls wrap within their column instead of pushing past the card */}
          <CardHeader>
            <CardTitle>Savings</CardTitle>
            <CardDescription>{savingsSubtitle}</CardDescription>
            <CardAction className="flex flex-wrap items-center justify-end gap-x-4 gap-y-2">
              <CustomLegend categories={SAVINGS_SERIES} colors={SAVINGS_COLORS} />
              <Tabs value={accumulation} onValueChange={(value) => setAccumulation(value as SavingsAccumulation)}>
                <TabsList>
                  <TabsTrigger value="cumulative">Cumulative</TabsTrigger>
                  <TabsTrigger value="per-interval">{intervalLabel}</TabsTrigger>
                </TabsList>
              </Tabs>
            </CardAction>
          </CardHeader>
          <CardContent>
            <div data-testid="savings-over-time-chart">
              {accumulation === "cumulative" ? (
                <AreaChart
                  data={overTime}
                  index="date"
                  categories={SAVINGS_SERIES}
                  colors={SAVINGS_COLORS}
                  valueFormatter={usd}
                  showLegend={false}
                  showDots={overTime.length <= MAX_POINTS_WITH_DOTS}
                />
              ) : (
                <BarChart
                  data={overTime}
                  index="date"
                  categories={SAVINGS_SERIES}
                  colors={SAVINGS_COLORS}
                  valueFormatter={usd}
                  showLegend={false}
                />
              )}
            </div>
          </CardContent>
        </Card>
        <Card>
          <CardHeader>
            <CardTitle>Recorded estimates by driver</CardTitle>
            <CardDescription>Independent estimates use different baselines and are not additive.</CardDescription>
          </CardHeader>
          <CardContent>
            <div data-testid="driver-estimates-chart">
              <BarChart
                className="h-80"
                data={byDriver}
                index="driver"
                categories={["spend"]}
                colors={byDriver.map((d) => d.color)}
                colorByDatum
                layout="vertical"
                yAxisWidth={130}
                valueFormatter={usd}
                showLegend={false}
              />
            </div>
          </CardContent>
        </Card>
      </div>

      {canViewProxyWideCostData && (
        <Card>
          <CardHeader>
            <CardTitle>Spend by tool</CardTitle>
            <p className="text-sm text-muted-foreground">
              Spend on requests that invoked each tool (MCP and client-side tools); declaring a tool without invoking it
              does not count. A request that invoked multiple tools counts its full spend toward each, so this
              attributes rather than partitions spend.
            </p>
          </CardHeader>
          <CardContent>
            {topTools.length === 0 ? (
              <ToolSpendEmptyState loading={toolSpendLoading} failed={toolSpendFailed} onRetry={retryToolSpend} />
            ) : (
              <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
                <div data-testid="tool-spend-total-chart">
                  <p className="mb-2 text-sm font-medium text-muted-foreground">Total by tool</p>
                  <BarChart
                    data={topToolsChart}
                    index="tool_name"
                    categories={["spend"]}
                    colors={toolColors}
                    colorByDatum
                    layout="vertical"
                    yAxisWidth={140}
                    maxBarSize={64}
                    showLegend={false}
                    valueFormatter={usd}
                  />
                </div>
                <div data-testid="tool-spend-daily-chart">
                  <p className="mb-2 text-sm font-medium text-muted-foreground">Daily spend by tool</p>
                  <CustomLegend categories={topToolNames} colors={toolColors} />
                  <BarChart
                    data={dailyToolSeries}
                    index="date"
                    categories={topToolNames}
                    colors={toolColors}
                    stack
                    maxBarSize={64}
                    valueFormatter={usd}
                    showLegend={false}
                  />
                </div>
              </div>
            )}
          </CardContent>
        </Card>
      )}
    </div>
  );
};

export default UsageTab;
