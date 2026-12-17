import { render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { EMPTY_DAILY_ACTIVITY_METADATA } from "@/components/UsagePage/dailyActivityApi";
import type { DailyData, SpendMetrics } from "@/components/UsagePage/types";

const mockGetGeneralSettingsCall = vi.fn();

vi.mock("@/components/networking", () => ({
  getGeneralSettingsCall: (...args: unknown[]) => mockGetGeneralSettingsCall(...args),
}));

vi.mock("@/app/(dashboard)/router-settings/_components/general_settings", () => ({
  PromptCachingPanel: () => <div data-testid="caching-settings" />,
}));

const mockCacheLeakageCard = vi.fn();
const mockRequestsTable = vi.fn();

vi.mock("./PromptCachingRequestsTable", () => ({
  default: (props: unknown) => {
    mockRequestsTable(props);
    return <div data-testid="caching-requests" />;
  },
}));

vi.mock("./CacheLeakageCard", () => ({
  __esModule: true,
  default: (props: unknown) => {
    mockCacheLeakageCard(props);
    return <div data-testid="cache-leakage-card" />;
  },
}));

import PromptCachingTab from "./PromptCachingTab";

const metrics: SpendMetrics = {
  spend: 0,
  prompt_tokens: 12000,
  completion_tokens: 0,
  total_tokens: 12000,
  api_requests: 1,
  successful_requests: 1,
  failed_requests: 0,
  cache_read_input_tokens: 10000,
  cache_creation_input_tokens: 2000,
  prompt_caching_savings_spend: 1.25,
  gateway_injected_caching_savings_spend: 0.4,
};

const results: DailyData[] = [
  {
    date: "2026-09-01",
    metrics,
    breakdown: {
      models: {},
      model_groups: {},
      mcp_servers: {},
      providers: {},
      api_keys: {},
      entities: {},
    },
  },
];

describe("PromptCachingTab", () => {
  it("shows provider cache totals and keeps configuration after the analysis", async () => {
    mockGetGeneralSettingsCall.mockResolvedValue([]);
    const activity = {
      dateValue: {},
      onDateChange: vi.fn(),
      results,
      metadata: EMPTY_DAILY_ACTIVITY_METADATA,
      loading: false,
      failed: false,
      scope: {
        accessToken: "test-token",
        startTime: null,
        endTime: null,
        userId: null,
        apiKey: null,
      },
    };
    render(<PromptCachingTab accessToken="test-token" activity={activity} />);

    const summary = screen.getByTestId("prompt-caching-summary");
    expect(summary).toHaveTextContent("Provider prompt cache savings￥1.25");
    expect(summary).toHaveTextContent("Cache reads10,000");
    expect(summary).toHaveTextContent("Cache writes2,000");
    expect(summary).toHaveTextContent("LiteLLM-injected caching￥0.4000");
    expect(mockRequestsTable).toHaveBeenCalledWith({ accessToken: "test-token", dateValue: activity.dateValue });
    await waitFor(() => expect(mockCacheLeakageCard).toHaveBeenCalledWith(expect.objectContaining({ activity })));

    const settings = screen.getByTestId("caching-settings");
    expect(summary.compareDocumentPosition(settings) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(
      screen.getByTestId("caching-requests").compareDocumentPosition(settings) & Node.DOCUMENT_POSITION_FOLLOWING,
    ).toBeTruthy();
    await waitFor(() => expect(mockGetGeneralSettingsCall).toHaveBeenCalledWith("test-token"));
  });
});
