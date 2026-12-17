import React from "react";
import { act, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import i18n from "@/i18n/i18n";

const { useAuthorizedMock } = vi.hoisted(() => ({ useAuthorizedMock: vi.fn() }));

vi.mock("@/app/(dashboard)/hooks/useAuthorized", () => ({
  default: useAuthorizedMock,
}));

vi.mock("@/components/networking", () => ({
  organizationListCall: vi.fn().mockResolvedValue([]),
  dailyActivityAggregatedCall: vi.fn().mockResolvedValue({ results: [], metadata: {} }),
}));

vi.mock("@/components/shared/advanced_date_picker", () => ({
  __esModule: true,
  default: ({ label, showTimeRange, dateMode }: { label?: string; showTimeRange?: boolean; dateMode?: string }) => (
    <div
      data-testid="date-picker"
      data-label={label}
      data-show-time={String(showTimeRange)}
      data-date-mode={dateMode}
    />
  ),
}));

vi.mock("./UsageTab", () => ({ __esModule: true, default: () => <div data-testid="usage-tab" /> }));
vi.mock("./PromptCachingTab", () => ({ __esModule: true, default: () => <div data-testid="caching-tab" /> }));
vi.mock("./AutoRouterBenchmarksTab", () => ({
  __esModule: true,
  default: () => <div data-testid="autorouter-benchmarks-tab" />,
}));

import CostOptimizationView from "./CostOptimizationView";

const renderView = (userRole = "Admin") => {
  useAuthorizedMock.mockReturnValue({ accessToken: "test-token", userId: "u1", userRole });
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={queryClient}>
      <CostOptimizationView accessToken="test-token" userId="u1" userRole={userRole} />
    </QueryClientProvider>,
  );
};

describe("CostOptimizationView", () => {
  beforeEach(async () => {
    await i18n.changeLanguage("en");
    useAuthorizedMock.mockReturnValue({ accessToken: "test-token", userId: "u1", userRole: "Admin" });
  });

  afterEach(async () => {
    await i18n.changeLanguage("en");
  });

  it("renders the standard page header with the sidebar's Cost Optimization icon", () => {
    const { container } = renderView();

    expect(screen.getByRole("heading", { level: 1, name: "Cost Optimization" })).toBeInTheDocument();
    expect(screen.getByText(/Track and configure prompt caching/)).toBeInTheDocument();
    expect(container.querySelector(".lucide-piggy-bank")).not.toBeNull();
  });

  it("renders the remaining cost-optimization tabs", () => {
    renderView();

    expect(screen.getByText("Overall")).toBeInTheDocument();
    expect(screen.getByText("Prompt Caching")).toBeInTheDocument();
    expect(screen.getByText("Auto-Router")).toBeInTheDocument();
  });

  it("defaults to the Overall tab and switches the active tab on click", () => {
    renderView();

    expect(screen.getByRole("tab", { name: "Overall" })).toHaveAttribute("aria-selected", "true");
    expect(screen.getByRole("tab", { name: "Prompt Caching" })).toHaveAttribute("aria-selected", "false");

    fireEvent.click(screen.getByRole("tab", { name: "Prompt Caching" }));

    expect(screen.getByRole("tab", { name: "Overall" })).toHaveAttribute("aria-selected", "false");
    expect(screen.getByRole("tab", { name: "Prompt Caching" })).toHaveAttribute("aria-selected", "true");
  });

  it("keeps English by default and only shows Chinese when that language is selected", async () => {
    renderView();

    expect(screen.getByRole("heading", { level: 1, name: "Cost Optimization" })).toBeInTheDocument();
    expect(screen.getByRole("tab", { name: "Overall" })).toBeInTheDocument();
    expect(screen.queryByText("成本优化")).not.toBeInTheDocument();

    await act(async () => {
      await i18n.changeLanguage("zh-CN");
    });

    expect(screen.getByRole("heading", { level: 1, name: "成本优化" })).toBeInTheDocument();
    expect(screen.getByRole("tab", { name: "总览" })).toBeInTheDocument();

    await act(async () => {
      await i18n.changeLanguage("en");
    });

    expect(screen.getByRole("heading", { level: 1, name: "Cost Optimization" })).toBeInTheDocument();
    expect(screen.getByRole("tab", { name: "Overall" })).toBeInTheDocument();
  });

  it("uses one page-level UTC date range for every tab", () => {
    renderView();

    const picker = screen.getByTestId("date-picker");
    expect(picker).toHaveAttribute("data-label", "Select UTC date range");
    expect(picker).toHaveAttribute("data-show-time", "false");
    expect(picker).toHaveAttribute("data-date-mode", "utc");
    expect(screen.getByText("Dates use UTC day buckets")).toBeInTheDocument();
  });

  // Unlike the other three pages in this cleanup, Cost Optimization keeps its
  // nav entry for internal users: the Overall tab runs on /user/daily/activity,
  // which every role may call. Only the tabs reading proxy-wide config and
  // telemetry (/config/list, /auto_router/benchmarks, guardrail management)
  // are proxy-admin-only, so those are what disappear.
  describe("proxy-admin-only tabs", () => {
    it.each(["Internal User", "Internal Viewer", "Org Admin"])("shows %s the Overall tab only", (userRole) => {
      renderView(userRole);

      expect(screen.getByRole("tab", { name: "Overall" })).toBeInTheDocument();
      expect(screen.queryByRole("tab", { name: "Prompt Caching" })).not.toBeInTheDocument();
      expect(screen.queryByRole("tab", { name: "Auto-Router" })).not.toBeInTheDocument();
    });

    it("never mounts the panels behind the admin-only endpoints for an internal user", () => {
      renderView("Internal User");

      expect(screen.getByTestId("usage-tab")).toBeInTheDocument();
      expect(screen.queryByTestId("caching-tab")).not.toBeInTheDocument();
      expect(screen.queryByTestId("autorouter-benchmarks-tab")).not.toBeInTheDocument();
    });
  });
});
