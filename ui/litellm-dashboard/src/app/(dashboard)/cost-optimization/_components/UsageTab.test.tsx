import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { ToolSpendResponse } from "@/components/networking";

import { EMPTY_DAILY_ACTIVITY_METADATA } from "@/components/UsagePage/dailyActivityApi";
import type { DailyData, SpendMetrics } from "@/components/UsagePage/types";

const mockGetToolSpend = vi.fn();

const { useAuthorizedMock } = vi.hoisted(() => ({ useAuthorizedMock: vi.fn() }));

vi.mock("@/app/(dashboard)/hooks/useAuthorized", () => ({
  default: useAuthorizedMock,
}));

// useCan reaches useOrganizations (react-query) through useIsOrgAdmin; stub the
// org-admin leg so role gating flows through hasCapability without a QueryClient
vi.mock("@/app/(dashboard)/hooks/useIsOrgAdmin", () => ({
  default: () => false,
}));

vi.mock("@/components/networking", () => ({
  getToolSpend: (...args: unknown[]) => mockGetToolSpend(...args),
}));

vi.mock("@/components/shared/advanced_date_picker", () => ({
  __esModule: true,
  default: () => <div data-testid="date-picker" />,
}));

vi.mock("@/components/shared/charts", () => ({
  AreaChart: ({ data, categories }: { data: unknown; categories: string[] }) => (
    <div data-testid="area-chart" data-categories={categories.join(",")} data-series={JSON.stringify(data)} />
  ),
  BarChart: ({
    data,
    categories,
    colors,
    showLegend,
    maxBarSize,
    stack,
    colorByDatum,
    layout,
  }: {
    data: unknown;
    categories: string[];
    colors?: readonly string[];
    showLegend?: boolean;
    maxBarSize?: number;
    stack?: boolean;
    colorByDatum?: boolean;
    layout?: string;
  }) => (
    <div
      data-testid="bar-chart"
      data-categories={categories.join(",")}
      data-colors={(colors ?? []).join(",")}
      data-show-legend={String(showLegend ?? true)}
      data-max-bar-size={maxBarSize === undefined ? "" : String(maxBarSize)}
      data-stack={String(stack ?? false)}
      data-color-by-datum={String(colorByDatum ?? false)}
      data-layout={layout ?? "horizontal"}
      data-series={JSON.stringify(data)}
    />
  ),
  CustomLegend: ({ categories }: { categories: readonly string[] }) => (
    <div data-testid="chart-legend">{categories.join(",")}</div>
  ),
  SEQUENTIAL_COLOR_RAMP: ["indigo", "blue", "sky", "cyan"],
}));

import UsageTab from "./UsageTab";

const emptyToolSpend: ToolSpendResponse = { by_tool: [], daily: [], start_date: null, end_date: null };

const baseMetrics = (overrides: Partial<SpendMetrics>): SpendMetrics => ({
  spend: 0,
  prompt_tokens: 0,
  completion_tokens: 0,
  total_tokens: 0,
  api_requests: 0,
  successful_requests: 0,
  failed_requests: 0,
  cache_read_input_tokens: 0,
  cache_creation_input_tokens: 0,
  ...overrides,
});

const day = (date: string, metrics: Partial<SpendMetrics>): DailyData => ({
  date,
  metrics: baseMetrics(metrics),
  breakdown: {
    models: {},
    model_groups: {},
    mcp_servers: {},
    providers: {},
    api_keys: {},
    entities: {},
  },
});

interface RenderOptions {
  toolSpend?: ToolSpendResponse;
  toolSpendError?: Error;
  from?: Date;
  to?: Date;
  userRole?: string;
}

const renderWith = (results: DailyData[], options: RenderOptions = {}) => {
  const {
    toolSpend = emptyToolSpend,
    from = new Date(2026, 6, 1),
    to = new Date(2026, 6, 14),
    userRole = "Admin",
    toolSpendError,
  } = options;
  if (toolSpendError) {
    mockGetToolSpend.mockRejectedValue(toolSpendError);
  } else {
    mockGetToolSpend.mockResolvedValue(toolSpend);
  }
  useAuthorizedMock.mockReturnValue({ accessToken: "test-token", userId: "u1", userRole });
  return render(
    <UsageTab
      accessToken="test-token"
      activity={{
        dateValue: { from, to },
        onDateChange: vi.fn(),
        results,
        metadata: EMPTY_DAILY_ACTIVITY_METADATA,
        loading: false,
        failed: false,
        scope: {
          accessToken: "test-token",
          startTime: from,
          endTime: to,
          userId: null,
          apiKey: null,
        },
      }}
    />,
  );
};

const readSeries = (element: HTMLElement) => JSON.parse(element.getAttribute("data-series") ?? "[]");

describe("UsageTab", () => {
  beforeEach(() => {
    mockGetToolSpend.mockReset();
  });

  afterEach(() => {
    vi.useRealTimers();
    vi.unstubAllEnvs();
  });

  it("shows provider caching as the headline and LiteLLM injection as attribution", async () => {
    const firstDay: Partial<SpendMetrics> = {
      compression_savings_spend: 0.04,
      prompt_caching_savings_spend: 0.006,
      gateway_injected_caching_savings_spend: 0.004,
      compression_saved_tokens: 40000,
    };
    const secondDay: Partial<SpendMetrics> = {
      compression_savings_spend: 0.1,
      prompt_caching_savings_spend: 0.01,
      gateway_injected_caching_savings_spend: 0.006,
      compression_saved_tokens: 100000,
    };
    renderWith([day("2026-07-12", firstDay), day("2026-07-13", secondDay)]);

    await screen.findByText("No tool usage in this range.");

    expect(screen.getByTestId("summary-card-provider-prompt-cache-savings")).toHaveTextContent("￥0.0160");
    expect(screen.getByTestId("summary-card-litellm-injected-caching")).toHaveTextContent("￥0.0100");
    expect(screen.getByTestId("summary-card-compression-savings")).toHaveTextContent("￥0.1400");
    expect(screen.getByTestId("summary-card-compression-savings")).toHaveTextContent("140,000 tokens compressed");
    expect(screen.getByText(/use different baselines and are not added together/)).toBeInTheDocument();
  });

  const twoDays = () => [
    day("2026-07-12", {
      compression_savings_spend: 0.04,
      prompt_caching_savings_spend: 0.006,
      gateway_injected_caching_savings_spend: 0.006,
    }),
    day("2026-07-13", {
      compression_savings_spend: 0.1,
      prompt_caching_savings_spend: 0.01,
      gateway_injected_caching_savings_spend: 0.01,
    }),
  ];

  it("opens on a running total anchored at $0 at the start of the range", () => {
    renderWith(twoDays());

    // Cumulative prepends a synthetic $0 point at the range start (Jul 1) so the
    // line rises from zero rather than floating; the daily running totals follow.
    const series = readSeries(screen.getByTestId("area-chart"));
    expect(series).toHaveLength(3);
    expect(series[0]).toMatchObject({ date: "Jul 1", Compression: 0, "Prompt caching": 0 });
    expect(series[1]).toMatchObject({ Compression: 0.04, "Prompt caching": 0.006 });
    expect(series[2].Compression).toBeCloseTo(0.14, 5);
    expect(series[2]["Prompt caching"]).toBeCloseTo(0.016, 5);
  });

  it("rises from $0 to the day's cumulative total for a single-day range", () => {
    // The original complaint: a one-day range plotted a single floating dot. The
    // synthetic start anchor gives the line a zero origin to climb from.
    const oneDay = new Date(2026, 6, 24);
    renderWith(
      [
        day("2026-07-24", {
          compression_savings_spend: 0.2,
          prompt_caching_savings_spend: 0.05,
          gateway_injected_caching_savings_spend: 0.05,
        }),
      ],
      {
        from: oneDay,
        to: oneDay,
      },
    );

    const series = readSeries(screen.getByTestId("area-chart"));
    expect(series).toHaveLength(2);
    expect(series[0]).toMatchObject({ date: "Jul 24", Compression: 0, "Prompt caching": 0 });
    expect(series[1]).toMatchObject({ date: "Jul 24", Compression: 0.2, "Prompt caching": 0.05 });
  });

  it("plots the daily series oldest first even though the rollup arrives newest first", async () => {
    // The daily activity endpoint returns days newest first; the chart must
    // still read left to right in time, and the running total must climb toward
    // the newest day, not fall away from it.
    const newestFirst = [
      day("2026-07-13", { prompt_caching_savings_spend: 0.1, gateway_injected_caching_savings_spend: 0.1 }),
      day("2026-07-12", { prompt_caching_savings_spend: 0.04, gateway_injected_caching_savings_spend: 0.04 }),
    ];
    renderWith(newestFirst);

    // The $0 anchor leads, then the days climb oldest to newest.
    const cumulative = readSeries(screen.getByTestId("area-chart"));
    expect(cumulative.map((p: { date: string }) => p.date)).toEqual(["Jul 1", "Jul 12", "Jul 13"]);
    expect(cumulative[1]["Prompt caching"]).toBeCloseTo(0.04, 5);
    expect(cumulative[2]["Prompt caching"]).toBeCloseTo(0.14, 5);
    expect(cumulative[2]["Prompt caching"]).toBeGreaterThan(cumulative[1]["Prompt caching"]);

    await userEvent.click(screen.getByRole("tab", { name: "Per day" }));
    const perDay = readSeries(within(screen.getByTestId("savings-over-time-chart")).getByTestId("bar-chart"));
    expect(perDay.map((p: { date: string }) => p.date)).toEqual(["Jul 12", "Jul 13"]);
  });

  it("draws bars of the raw per-interval readings on the other tab", async () => {
    renderWith(twoDays());

    // Cumulative opens on the area line.
    expect(screen.getByTestId("area-chart")).toBeInTheDocument();

    await userEvent.click(screen.getByRole("tab", { name: "Per day" }));

    // Per day switches to a bar chart of the unaccumulated daily savings, with no
    // synthetic anchor prepended.
    expect(screen.queryByTestId("area-chart")).not.toBeInTheDocument();
    const series = readSeries(within(screen.getByTestId("savings-over-time-chart")).getByTestId("bar-chart"));
    expect(series).toHaveLength(2);
    expect(series[0]).toMatchObject({ Compression: 0.04, "Prompt caching": 0.006 });
    expect(series[1]).toMatchObject({ Compression: 0.1, "Prompt caching": 0.01 });
  });

  it("says what the line means and over what range", async () => {
    renderWith(twoDays());

    expect(screen.getByText("Running total by driver · Jul 1 – Jul 14 (UTC)")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("tab", { name: "Per day" }));
    expect(screen.getByText("Recorded estimate per day · Jul 1 – Jul 14 (UTC)")).toBeInTheDocument();
  });

  it("builds a signed horizontal driver chart from range totals", () => {
    renderWith(twoDays());

    const chart = within(screen.getByTestId("driver-estimates-chart")).getByTestId("bar-chart");
    expect(readSeries(chart)).toEqual([
      { driver: "Compression", color: "emerald", spend: expect.closeTo(0.14, 5) },
      { driver: "Prompt caching", color: "blue", spend: expect.closeTo(0.016, 5) },
    ]);
    expect(chart).toHaveAttribute("data-layout", "vertical");
    expect(chart).toHaveAttribute("data-color-by-datum", "true");
    expect(chart).toHaveAttribute("data-show-legend", "false");
    expect(screen.getByText(/different baselines and are not additive/)).toBeInTheDocument();
  });

  it("omits a zero driver from the recorded-estimate chart", () => {
    renderWith([day("2026-07-12", { compression_savings_spend: 0.04 })]);

    const chart = within(screen.getByTestId("driver-estimates-chart")).getByTestId("bar-chart");
    expect(readSeries(chart)).toEqual([{ driver: "Compression", color: "emerald", spend: expect.closeTo(0.04, 5) }]);
  });

  it("does not stack the per-day drivers, because one of them can be negative", async () => {
    // Stacking sums the series into one bar. Auto-router savings go negative when a
    // model switch pays for a cold cache, and that segment would be drawn below the
    // axis while the rest of the bar still read as the day's total.
    renderWith([
      day("2026-07-12", {
        compression_savings_spend: 0.1,
        gateway_injected_caching_savings_spend: 0.02,
        autorouter_savings_spend: -0.05,
      }),
    ]);

    await userEvent.click(screen.getByRole("tab", { name: "Per day" }));
    const bars = within(screen.getByTestId("savings-over-time-chart")).getByTestId("bar-chart");
    expect(bars).toHaveAttribute("data-stack", "false");
    expect(readSeries(bars)[0]).toMatchObject({ "Auto-router": -0.05 });
  });

  it("lays the savings header out with the card's own slots so nothing shifts between tabs", async () => {
    // The subtitle differs in length between the tabs. Hand-rolled rows made it compete
    // with the legend and the toggle for
    // width, so the header grew a line on one tab and the chart moved with it. CardHeader
    // sizes the action column to its content and gives the rest to the title column.
    const { container } = renderWith(twoDays());

    const header = () => {
      const legend = screen.getByTestId("chart-legend");
      const action = legend.closest('[data-slot="card-action"]') as HTMLElement;
      const cardHeader = action.parentElement as HTMLElement;
      const description = cardHeader.querySelector('[data-slot="card-description"]') as HTMLElement;
      return { action, cardHeader, description };
    };

    const before = header();
    expect(before.action).toBeTruthy();
    expect(before.description).toBeTruthy();
    // the toggle rides in the same action slot as the legend, so neither moves alone
    expect(before.action.contains(screen.getByRole("tablist"))).toBe(true);
    // the subtitle lives outside that slot, so its length cannot reposition the controls
    expect(before.action.contains(before.description)).toBe(false);
    expect(before.description).toHaveTextContent(/Running total by driver/);

    await userEvent.click(screen.getByRole("tab", { name: "Per day" }));

    const after = header();
    expect(after.action).toBe(before.action);
    expect(after.cardHeader).toBe(before.cardHeader);
    expect(after.action.contains(after.description)).toBe(false);
    expect(after.description).toHaveTextContent(/Recorded estimate per day/);
    expect(container).toHaveTextContent(/Savings/);
  });

  it("shows a losing auto-router route as a signed estimate without altering unrelated cards", () => {
    renderWith([
      day("2026-07-12", {
        compression_savings_spend: 0.1,
        prompt_caching_savings_spend: 0.02,
        gateway_injected_caching_savings_spend: 0.02,
        autorouter_savings_spend: -0.05,
      }),
    ]);

    expect(screen.getByTestId("summary-card-provider-prompt-cache-savings")).toHaveTextContent("￥0.0200");
    expect(screen.getByTestId("summary-card-litellm-injected-caching")).toHaveTextContent("￥0.0200");
    expect(screen.getByTestId("summary-card-auto-router-savings")).toHaveTextContent("-￥0.0500");

    const chart = within(screen.getByTestId("driver-estimates-chart")).getByTestId("bar-chart");
    expect(readSeries(chart)).toEqual([
      { driver: "Compression", color: "emerald", spend: expect.closeTo(0.1, 5) },
      { driver: "Prompt caching", color: "blue", spend: expect.closeTo(0.02, 5) },
      { driver: "Auto-router", color: "amber", spend: expect.closeTo(-0.05, 5) },
    ]);
  });

  it("carries auto-router savings into its card, driver chart, and cumulative series", () => {
    renderWith([
      day("2026-07-12", {
        compression_savings_spend: 0.04,
        prompt_caching_savings_spend: 0.006,
        gateway_injected_caching_savings_spend: 0.006,
        autorouter_savings_spend: 0.02,
      }),
      day("2026-07-13", {
        compression_savings_spend: 0.1,
        prompt_caching_savings_spend: 0.01,
        gateway_injected_caching_savings_spend: 0.01,
        autorouter_savings_spend: 0.05,
      }),
    ]);

    expect(screen.getByTestId("summary-card-compression-savings")).toHaveTextContent("￥0.1400");
    expect(screen.getByTestId("summary-card-provider-prompt-cache-savings")).toHaveTextContent("￥0.0160");
    expect(screen.getByTestId("summary-card-auto-router-savings")).toHaveTextContent("￥0.0700");

    const chart = within(screen.getByTestId("driver-estimates-chart")).getByTestId("bar-chart");
    expect(readSeries(chart)).toEqual([
      { driver: "Compression", color: "emerald", spend: expect.closeTo(0.14, 5) },
      { driver: "Prompt caching", color: "blue", spend: expect.closeTo(0.016, 5) },
      { driver: "Auto-router", color: "amber", spend: expect.closeTo(0.07, 5) },
    ]);

    // And the cumulative line accumulates the auto-router series alongside the others.
    const series = readSeries(screen.getByTestId("area-chart"));
    expect(series[2]["Auto-router"]).toBeCloseTo(0.07, 5);
  });

  it("renders spend-by-tool bars from the tool spend endpoint", async () => {
    const toolSpend = {
      by_tool: [
        { tool_name: "search", spend: 4.0, call_count: 3, total_tokens: 150 },
        { tool_name: "read_file", spend: 1.0, call_count: 2, total_tokens: 50 },
      ],
      daily: [{ date: "2026-07-12", tool_name: "search", spend: 4.0, call_count: 3 }],
      start_date: "2026-07-12",
      end_date: "2026-07-12",
    };
    renderWith([day("2026-07-12", {})], { toolSpend });

    const chart = await within(await screen.findByTestId("tool-spend-total-chart")).findByTestId("bar-chart");
    const series = readSeries(chart);
    expect(series[0]).toMatchObject({ tool_name: "search", spend: 4.0 });
    // The 64px bar cap is this card's opt-in; the shared BarChart must not cap
    // by default (other consumers keep their pre-existing geometry).
    expect(chart).toHaveAttribute("data-max-bar-size", "64");
  });

  it("renders the tool legend once outside the charts, with both charts sharing the tool colors", async () => {
    const toolSpend = {
      by_tool: [
        { tool_name: "search", spend: 4.0, call_count: 3, total_tokens: 150 },
        { tool_name: "read_file", spend: 1.0, call_count: 2, total_tokens: 50 },
      ],
      daily: [{ date: "2026-07-12", tool_name: "search", spend: 4.0, call_count: 3 }],
      start_date: "2026-07-12",
      end_date: "2026-07-12",
    };
    renderWith([day("2026-07-12", {})], { toolSpend });

    const totalByTool = await within(await screen.findByTestId("tool-spend-total-chart")).findByTestId("bar-chart");
    const dailyByTool = await within(await screen.findByTestId("tool-spend-daily-chart")).findByTestId("bar-chart");
    expect(dailyByTool).toHaveAttribute("data-show-legend", "false");
    expect(totalByTool).toHaveAttribute("data-colors", dailyByTool.getAttribute("data-colors"));

    const toolLegends = screen
      .getAllByTestId("chart-legend")
      .filter((legend) => legend.textContent === "search,read_file");
    expect(toolLegends).toHaveLength(1);
  });

  // `/v1/tool/spend` is proxy-admin-only while the daily-activity charts around
  // it are not, so this one card is dropped rather than the whole tab.
  describe("proxy-admin-only spend-by-tool card", () => {
    const toolSpend = {
      by_tool: [{ tool_name: "search", spend: 4.0, call_count: 3, total_tokens: 150 }],
      daily: [{ date: "2026-07-12", tool_name: "search", spend: 4.0, call_count: 3 }],
      start_date: "2026-07-12",
      end_date: "2026-07-12",
    };

    it.each(["Internal User", "Internal Viewer", "Org Admin"])(
      "hides the card and never calls the endpoint for %s",
      async (userRole) => {
        renderWith([day("2026-07-12", { compression_savings_spend: 0.04 })], {
          toolSpend,
          userRole,
        });

        // Liveness gate: the daily-activity charts still render for this role,
        // so the absence below is the gate, not an empty tab.
        expect(screen.getByTestId("driver-estimates-chart")).toBeInTheDocument();
        expect(screen.queryByText("Spend by tool")).not.toBeInTheDocument();
        await vi.waitFor(() => expect(mockGetToolSpend).not.toHaveBeenCalled());
      },
    );

    it("keeps the card and the endpoint call for an admin", async () => {
      renderWith([day("2026-07-12", { compression_savings_spend: 0.04 })], { toolSpend });

      expect(await screen.findByText("Spend by tool")).toBeInTheDocument();
      expect(mockGetToolSpend).toHaveBeenCalled();
    });

    it("sends the selected local calendar dates to tool spend", async () => {
      vi.stubEnv("TZ", "Asia/Shanghai");
      const from = new Date("2026-11-15T16:00:00.000Z");
      const to = new Date("2026-12-16T15:59:59.999Z");

      renderWith([], { from, to, toolSpend });

      await vi.waitFor(() => expect(mockGetToolSpend).toHaveBeenCalledWith("test-token", "2026-11-16", "2026-12-16"));
    });

    it("includes the current UTC day when a local range ends today west of UTC", async () => {
      vi.stubEnv("TZ", "America/Los_Angeles");
      vi.useFakeTimers({ toFake: ["Date"] });
      vi.setSystemTime(new Date("2026-09-20T03:00:00.000Z"));
      const from = new Date(2026, 8, 18);
      const to = new Date(2026, 8, 19, 12);

      renderWith([], { from, to, toolSpend });

      await vi.waitFor(() => expect(mockGetToolSpend).toHaveBeenCalledWith("test-token", "2026-09-18", "2026-09-20"));
    });

    it("shows an error with retry instead of an empty tool-spend state", async () => {
      renderWith([day("2026-07-12", {})], { toolSpendError: new Error("offline") });

      expect(await screen.findByRole("alert")).toHaveTextContent("Could not load tool spend.");
      mockGetToolSpend.mockResolvedValueOnce(emptyToolSpend);
      await userEvent.click(screen.getByRole("button", { name: "Retry" }));

      expect(await screen.findByText("No tool usage in this range.")).toBeInTheDocument();
      expect(screen.queryByRole("alert")).not.toBeInTheDocument();
      expect(mockGetToolSpend).toHaveBeenCalledTimes(2);
    });
  });
});
