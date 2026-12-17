"use client";

import React, { useMemo } from "react";
import { useTranslation } from "react-i18next";

import SummaryCard from "@/components/shared/SummaryCard";
import {
  autorouterOf,
  cachingOf,
  compressionOf,
  gatewayAttributedCachingOf,
  injectedCachingHintKey,
  savedTokensOf,
  sumOverDays,
  usd,
} from "@/app/(dashboard)/cost-optimization/_components/costOptimizationUtils";
import { DailyData } from "@/components/UsagePage/types";
import { formatNumberWithCommas } from "@/utils/dataUtils";

const useSavingsTotals = (results: DailyData[]) =>
  useMemo(
    () => ({
      compression: sumOverDays(results, compressionOf),
      caching: sumOverDays(results, cachingOf),
      autorouter: sumOverDays(results, autorouterOf),
      gatewayAttributedCaching: sumOverDays(results, gatewayAttributedCachingOf),
      savedTokens: sumOverDays(results, savedTokensOf),
    }),
    [results],
  );

const SavingsTiles = ({ results, isLoading }: { results: DailyData[]; isLoading: boolean }) => {
  const { t } = useTranslation();
  const totals = useSavingsTotals(results);
  const injectedHint = t(
    `costOptimization.summary.injectedHints.${injectedCachingHintKey(totals.gatewayAttributedCaching, isLoading)}`,
  );

  return (
    <div className="space-y-2">
      <div className="grid grid-cols-1 gap-6 sm:grid-cols-2 lg:grid-cols-4">
        <SummaryCard
          label={t("costOptimization.summary.providerPromptCacheSavings")}
          value={usd(totals.caching)}
          hint={t("costOptimization.summary.netAfterWritePremiums")}
          info={t("costOptimization.summary.providerPromptCacheInfo")}
        />
        <SummaryCard
          label={t("costOptimization.summary.litellmInjectedCaching")}
          value={usd(totals.gatewayAttributedCaching)}
          hint={injectedHint}
          info={t("costOptimization.summary.litellmInjectedInfo")}
        />
        <SummaryCard
          label={t("costOptimization.summary.compressionSavings")}
          value={usd(totals.compression)}
          hint={t("costOptimization.summary.tokensCompressed", { tokens: formatNumberWithCommas(totals.savedTokens) })}
          info={t("costOptimization.summary.compressionInfo")}
        />
        <SummaryCard
          label={t("costOptimization.summary.autoRouterSavings")}
          value={usd(totals.autorouter)}
          hint={t("costOptimization.summary.estimatedAgainstBaseline")}
          info={t("costOptimization.summary.autoRouterInfo")}
        />
      </div>
      <p className="text-xs text-muted-foreground">{t("costOptimization.summary.notAdditive")}</p>
    </div>
  );
};

export default SavingsTiles;
