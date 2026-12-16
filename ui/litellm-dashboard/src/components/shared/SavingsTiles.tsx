"use client";

import React, { useMemo } from "react";

import SummaryCard from "@/components/shared/SummaryCard";
import {
  autorouterOf,
  cachingOf,
  compressionOf,
  gatewayAttributedCachingOf,
  injectedCachingHint,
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
  const totals = useSavingsTotals(results);
  const injectedHint = injectedCachingHint(totals.gatewayAttributedCaching, isLoading);

  return (
    <div className="space-y-2">
      <div className="grid grid-cols-1 gap-6 sm:grid-cols-2 lg:grid-cols-4">
        <SummaryCard
          label="Provider prompt cache savings"
          value={usd(totals.caching)}
          hint="Net after cache-write premiums"
          info="Net prompt-cache savings across all sources: cache-read discounts less cache-write premiums. Includes client-supplied cache control and provider implicit caching."
        />
        <SummaryCard
          label="LiteLLM-injected caching"
          value={usd(totals.gatewayAttributedCaching)}
          hint={injectedHint}
          info="The portion of provider prompt-cache net savings from requests where LiteLLM added the cache breakpoints. Older logs may not record injection, so zero does not mean prompt caching is inactive."
        />
        <SummaryCard
          label="Compression savings"
          value={usd(totals.compression)}
          hint={`${formatNumberWithCommas(totals.savedTokens)} tokens compressed`}
          info="Estimated savings from tokens compression removed before the call, priced at the model's input rate."
        />
        <SummaryCard
          label="Auto-router savings"
          value={usd(totals.autorouter)}
          hint="Estimated against baseline"
          info="Sum of available per-request savings estimates against each router's highest-tier baseline, net of classifier cost. Requests without an estimate contribute nothing to this subtotal; this does not mean they saved zero. Historical records retain the estimator used when they were written. The Auto-router usage tab shows coverage for current estimates."
        />
      </div>
      <p className="text-xs text-muted-foreground">
        Provider prompt caching, compression, and auto-router use different baselines and are not added together.
      </p>
    </div>
  );
};

export default SavingsTiles;
