"use client";

import React, { useCallback, useEffect, useMemo, useState } from "react";
import { useTranslation } from "react-i18next";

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
  injectedCachingHintKey,
  sumOverDays,
  usd,
} from "./costOptimizationUtils";
import { DailyActivityRange } from "./useDailyActivityRange";

interface PromptCachingTabProps {
  accessToken: string | null;
  activity: DailyActivityRange;
}

const PromptCachingTab: React.FC<PromptCachingTabProps> = ({ accessToken, activity }) => {
  const { t } = useTranslation();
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
        toast.fromError(t("costOptimization.promptCaching.settingsLoadFailed"));
      });
  }, [accessToken, t]);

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
  const injectedHint = t(
    `costOptimization.summary.injectedHints.${injectedCachingHintKey(summary.gatewayInjected, activity.loading, unavailable)}`,
  );

  return (
    <div className="w-full space-y-6">
      <div data-testid="prompt-caching-summary" className="grid grid-cols-1 gap-6 sm:grid-cols-2 lg:grid-cols-4">
        <SummaryCard
          label={t("costOptimization.summary.providerPromptCacheSavings")}
          value={unavailable ? t("costOptimization.common.unavailable") : usd(summary.providerCaching)}
          hint={
            activity.loading
              ? t("costOptimization.common.loading")
              : t("costOptimization.summary.netAfterWritePremiums")
          }
          info={t("costOptimization.summary.providerPromptCacheInfo")}
        />
        <SummaryCard
          label={t("costOptimization.summary.cacheReads")}
          value={
            unavailable ? t("costOptimization.common.unavailable") : formatNumberWithCommas(summary.cacheReads)
          }
          hint={
            activity.loading
              ? t("costOptimization.common.loading")
              : t("costOptimization.summary.cacheReadsHint")
          }
          info={t("costOptimization.summary.cacheReadsInfo")}
        />
        <SummaryCard
          label={t("costOptimization.summary.cacheWrites")}
          value={
            unavailable ? t("costOptimization.common.unavailable") : formatNumberWithCommas(summary.cacheWrites)
          }
          hint={
            activity.loading
              ? t("costOptimization.common.loading")
              : t("costOptimization.summary.cacheWritesHint")
          }
          info={t("costOptimization.summary.cacheWritesInfo")}
        />
        <SummaryCard
          label={t("costOptimization.summary.litellmInjectedCaching")}
          value={unavailable ? t("costOptimization.common.unavailable") : usd(summary.gatewayInjected)}
          hint={injectedHint}
          info={t("costOptimization.summary.litellmInjectedInfo")}
        />
      </div>
      <PromptCachingRequestsTable accessToken={accessToken} dateValue={activity.dateValue} />
      <CacheLeakageCard activity={activity} />
      <PromptCachingPanel accessToken={accessToken} settings={settings} onChange={handleChange} />
    </div>
  );
};

export default PromptCachingTab;
