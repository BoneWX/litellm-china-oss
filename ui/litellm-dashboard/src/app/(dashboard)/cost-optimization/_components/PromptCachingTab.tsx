"use client";

import React, { useCallback, useEffect, useMemo, useState } from "react";

import { getGeneralSettingsCall } from "@/components/networking";
import SummaryCard from "@/components/shared/SummaryCard";
import { toast } from "@/lib/toast";
import { formatNumberWithCommas } from "@/utils/dataUtils";
import {
  PromptCachingPanel,
  generalSettingsItem,
} from "@/app/(dashboard)/router-settings/_components/general_settings";
import CacheLeakageCard from "./CacheLeakageCard";
import PromptCachingRequestsTable from "./PromptCachingRequestsTable";
import {
  cacheReadTokensOf,
  cacheWriteTokensOf,
  cachingOf,
  gatewayAttributedCachingOf,
  injectedCachingHint,
  sumOverDays,
  usd,
} from "./costOptimizationUtils";
import { DailyActivityRange } from "./useDailyActivityRange";

interface PromptCachingTabProps {
  accessToken: string | null;
  activity: DailyActivityRange;
}

const PromptCachingTab: React.FC<PromptCachingTabProps> = ({ accessToken, activity }) => {
  const [settings, setSettings] = useState<generalSettingsItem[]>([]);
  const summary = useMemo(
    () => ({
      providerCaching: sumOverDays(activity.results, cachingOf),
      gatewayInjected: sumOverDays(activity.results, gatewayAttributedCachingOf),
      cacheReads: sumOverDays(activity.results, cacheReadTokensOf),
      cacheWrites: sumOverDays(activity.results, cacheWriteTokensOf),
    }),
    [activity.results],
  );

  const loadSettings = useCallback(() => {
    if (!accessToken) {
      return;
    }
    getGeneralSettingsCall(accessToken)
      .then((data: generalSettingsItem[]) => setSettings(data))
      .catch((error) => {
        console.error("Failed to load prompt caching settings:", error);
        toast.fromError("Failed to load prompt caching settings");
      });
  }, [accessToken]);

  useEffect(() => {
    loadSettings();
  }, [loadSettings]);

  const handleChange = (fieldName: string, newValue: unknown) => {
    setSettings((prev) =>
      prev.map((setting) => (setting.field_name === fieldName ? { ...setting, field_value: newValue } : setting)),
    );
  };

  if (!accessToken) {
    return null;
  }

  const unavailable = activity.failed;
  const injectedHint = injectedCachingHint(summary.gatewayInjected, activity.loading, unavailable);

  return (
    <div className="w-full space-y-6">
      <div data-testid="prompt-caching-summary" className="grid grid-cols-1 gap-6 sm:grid-cols-2 lg:grid-cols-4">
        <SummaryCard
          label="Provider prompt cache savings"
          value={unavailable ? "Unavailable" : usd(summary.providerCaching)}
          hint={activity.loading ? "Loading..." : "Net after cache-write premiums"}
          info="Net prompt-cache savings across all sources: cache-read discounts less cache-write premiums. Includes client-supplied cache control and provider implicit caching."
        />
        <SummaryCard
          label="Cache reads"
          value={unavailable ? "Unavailable" : formatNumberWithCommas(summary.cacheReads)}
          hint={activity.loading ? "Loading..." : "Prompt tokens served from cache"}
          info="Input prompt tokens reported as cache reads by the model provider in the selected range."
        />
        <SummaryCard
          label="Cache writes"
          value={unavailable ? "Unavailable" : formatNumberWithCommas(summary.cacheWrites)}
          hint={activity.loading ? "Loading..." : "Prompt tokens written to cache"}
          info="Input prompt tokens reported as cache writes by the model provider in the selected range."
        />
        <SummaryCard
          label="LiteLLM-injected caching"
          value={unavailable ? "Unavailable" : usd(summary.gatewayInjected)}
          hint={injectedHint}
          info="The portion of provider prompt-cache net savings from requests where LiteLLM added the cache breakpoints. Older logs may not record injection, so zero does not mean prompt caching is inactive."
        />
      </div>
      <PromptCachingRequestsTable accessToken={accessToken} dateValue={activity.dateValue} />
      <CacheLeakageCard activity={activity} />
      <PromptCachingPanel accessToken={accessToken} settings={settings} onChange={handleChange} />
    </div>
  );
};

export default PromptCachingTab;
