import { describe, expect, it } from "vitest";
import {
  analyzeUserSpendAnomalies,
  previousPeriod,
  summarizeSessionDetail,
  summarizeSessionPortfolio,
} from "./spendAnalysis";

const period = { start_date: "2026-12-01", end_date: "2026-12-17" };
const comparisonPeriod = previousPeriod(period);

function metrics(input: {
  spend: number;
  requests: number;
  prompt: number;
  completion: number;
  cacheRead?: number;
  failed?: number;
}) {
  return {
    spend: input.spend,
    api_requests: input.requests,
    total_tokens: input.prompt + input.completion,
    prompt_tokens: input.prompt,
    completion_tokens: input.completion,
    cache_read_input_tokens: input.cacheRead ?? 0,
    cache_creation_input_tokens: 0,
    total_failed_requests: input.failed ?? 0,
  };
}

function usage(input: Parameters<typeof metrics>[0]) {
  const current = metrics(input);
  return {
    results: [
      {
        date: period.start_date,
        metrics: {
          ...current,
        },
      },
    ],
    metadata: {
      total_spend: current.spend,
      total_api_requests: current.api_requests,
      total_tokens: current.total_tokens,
      total_prompt_tokens: current.prompt_tokens,
      total_completion_tokens: current.completion_tokens,
      total_cache_read_input_tokens: current.cache_read_input_tokens,
      total_cache_creation_input_tokens: current.cache_creation_input_tokens,
      total_successful_requests: current.api_requests - current.total_failed_requests,
      total_failed_requests: current.total_failed_requests,
    },
  };
}

function log(overrides: Record<string, unknown> = {}) {
  return {
    request_id: "request-1",
    model: "deepseek-flash",
    model_id: "model-id",
    custom_llm_provider: "openai",
    user: "user-1",
    session_id: "session-1",
    call_type: "chat",
    status: "success",
    spend: 1,
    total_tokens: 11_000,
    prompt_tokens: 10_000,
    completion_tokens: 1_000,
    startTime: "2026-12-10T08:00:00Z",
    endTime: "2026-12-10T08:00:02Z",
    request_duration_ms: 2_000,
    ttft_ms: 300,
    cache_hit: false,
    messages: [{ role: "user", content: "private prompt" }],
    response: { choices: [{ message: { content: "private response" } }] },
    ...overrides,
  };
}

function page(data: unknown[], options: { total?: number; total_pages?: number; page?: number } = {}) {
  return {
    data,
    total: options.total ?? data.length,
    page: options.page ?? 1,
    page_size: 200,
    total_pages: options.total_pages ?? 1,
  };
}

describe("user spend anomaly analysis", () => {
  it("should calculate the immediately preceding equal-length period", () => {
    expect(previousPeriod({ start_date: "2026-12-01", end_date: "2026-12-17" })).toEqual({
      start_date: "2026-11-14",
      end_date: "2026-11-30",
    });
  });

  it("should identify review signals from aggregate and request metadata without returning content", () => {
    const topSpend = Array.from({ length: 10 }, (_, index) =>
      log({
        request_id: `spend-${index}`,
        spend: 12,
        prompt_tokens: 120_000,
        completion_tokens: 1_000,
        total_tokens: 121_000,
        model: index % 2 === 0 ? "openai/deepseek-flash" : "deepseek/deepseek-flash",
        custom_llm_provider: index % 2 === 0 ? "openai" : "deepseek",
      }),
    );
    const recent = Array.from({ length: 20 }, (_, index) =>
      log({
        request_id: `recent-${index}`,
        spend: index === 19 ? 5 : 1,
        prompt_tokens: 100_000 + index * 5_000,
        completion_tokens: 1_000,
        total_tokens: 101_000 + index * 5_000,
        cache_hit: false,
      }),
    );
    const invalid = [
      log({ request_id: "invalid-1", model: "unknown-model", spend: 0, prompt_tokens: 0, completion_tokens: 0 }),
      log({ request_id: "invalid-2", model: "unknown-model", spend: 0, prompt_tokens: 0, completion_tokens: 0 }),
    ];

    const result = analyzeUserSpendAnomalies({
      userId: "user-1",
      period,
      comparisonPeriod,
      currentUsage: usage({
        spend: 200,
        requests: 20,
        prompt: 2_000_000,
        completion: 20_000,
        cacheRead: 20_000,
        failed: 5,
      }),
      previousUsage: usage({ spend: 80, requests: 10, prompt: 1_000_000, completion: 10_000 }),
      topSpend: page(topSpend),
      topTokens: page(topSpend.slice(0, 2)),
      recentLogs: page(recent),
      invalidModelLogs: page(invalid, { total: 120 }),
    });

    expect(result.spend_change_percent).toBe(150);
    expect(result.current.average_prompt_tokens).toBe(100_000);
    expect(result.current.input_output_ratio).toBe(100);
    expect(result.current.cache_read_ratio).toBe(0.01);
    expect(result.recent_sample).toMatchObject({
      request_count: 20,
      prompt_tokens_p50: 145_000,
      cache_hit_rate: 0,
    });
    expect(result.signals.map(({ code }) => code)).toEqual(
      expect.arrayContaining([
        "spend_more_than_doubled",
        "high_context_usage",
        "high_input_output_ratio",
        "low_cache_reuse",
        "elevated_failure_rate",
        "invalid_model_requests",
        "spend_concentrated_in_few_requests",
        "multiple_providers_for_same_model",
      ]),
    );
    expect(result.signals.find(({ code }) => code === "invalid_model_requests")?.evidence).toEqual({ count: 120 });
    expect(result.top_spend_requests[0]).toMatchObject({
      request_id: "spend-0",
      model: "openai/deepseek-flash",
      provider: "openai",
      spend_usd: 12,
    });
    expect(JSON.stringify(result).length).toBeLessThan(24_000);
    expect(JSON.stringify(result)).not.toContain("private prompt");
    expect(JSON.stringify(result)).not.toContain("private response");
  });

  it("should not label ordinary low-volume usage as anomalous", () => {
    const ordinary = [
      log({
        request_id: "ordinary-1",
        spend: 2,
        prompt_tokens: 1_000,
        completion_tokens: 500,
        total_tokens: 1_500,
        cache_hit: true,
      }),
      log({
        request_id: "ordinary-2",
        spend: 2,
        prompt_tokens: 1_000,
        completion_tokens: 500,
        total_tokens: 1_500,
        cache_hit: true,
      }),
    ];
    const result = analyzeUserSpendAnomalies({
      userId: "user-1",
      period,
      comparisonPeriod,
      currentUsage: usage({ spend: 20, requests: 10, prompt: 10_000, completion: 5_000, cacheRead: 8_000 }),
      previousUsage: usage({ spend: 18, requests: 10, prompt: 10_000, completion: 5_000, cacheRead: 8_000 }),
      topSpend: page(ordinary),
      topTokens: page(ordinary),
      recentLogs: page(ordinary),
      invalidModelLogs: page([]),
    });

    expect(result.signals).toEqual([]);
    expect(result.spend_change_percent).toBe(11.11);
  });

  it("should flag spend that appears with no recorded previous-period baseline", () => {
    const result = analyzeUserSpendAnomalies({
      userId: "user-1",
      period,
      comparisonPeriod,
      currentUsage: usage({ spend: 25, requests: 2, prompt: 2_000, completion: 500 }),
      previousUsage: usage({ spend: 0, requests: 0, prompt: 0, completion: 0 }),
      topSpend: page([log({ request_id: "new-spend", spend: 25 })]),
      topTokens: page([]),
      recentLogs: page([log({ request_id: "new-spend", spend: 25 })]),
      invalidModelLogs: page([]),
    });

    expect(result.spend_change_percent).toBeNull();
    expect(result.signals).toContainEqual(
      expect.objectContaining({
        code: "new_spend_without_previous_baseline",
        severity: "warning",
        evidence: { current: 25, previous: 0 },
      }),
    );
  });
});

describe("session cost analysis", () => {
  it("should return an empty portfolio when the user has no sessions in the period", () => {
    expect(summarizeSessionPortfolio([page([], { total: 0, total_pages: 0 })])).toEqual({
      sessions_scanned: 0,
      total_sessions_reported: 0,
      pages_scanned: 1,
      results_truncated: false,
      top_sessions: [],
    });
  });

  it("should rank sessions by enriched spend and surface context-heavy sessions", () => {
    const expensive = log({
      request_id: "session-log-1",
      session_id: "session-expensive",
      spend: 4,
      prompt_tokens: 200_000,
      completion_tokens: 1_000,
      session_total_count: 20,
      session_total_spend: 100,
      session_total_prompt_tokens: 4_000_000,
      session_total_completion_tokens: 50_000,
      session_total_tokens: 4_050_000,
      session_cache_hit_count: 1,
    });
    const ordinary = log({
      request_id: "session-log-2",
      session_id: "session-ordinary",
      spend: 2,
      prompt_tokens: 1_000,
      completion_tokens: 500,
      session_total_count: 4,
      session_total_spend: 8,
      session_total_prompt_tokens: 4_000,
      session_total_completion_tokens: 2_000,
      session_total_tokens: 6_000,
      session_cache_hit_count: 3,
    });

    const portfolio = summarizeSessionPortfolio([page([ordinary, expensive], { total: 12, total_pages: 3 })]);

    expect(portfolio).toMatchObject({
      sessions_scanned: 2,
      total_sessions_reported: 12,
      pages_scanned: 1,
      results_truncated: true,
    });
    expect(portfolio.top_sessions.map(({ session_id }) => session_id)).toEqual([
      "session-expensive",
      "session-ordinary",
    ]);
    expect(portfolio.top_sessions[0]).toMatchObject({
      spend_usd: 100,
      average_prompt_tokens: 200_000,
      input_output_ratio: 80,
      representative_provider: "openai",
    });
    expect(portfolio.top_sessions[0].flags.map(({ code }) => code)).toEqual(
      expect.arrayContaining(["high_context_usage", "high_input_output_ratio", "low_cache_reuse"]),
    );
    expect(portfolio.top_sessions[1].flags).toEqual([]);
  });

  it("should detect context growth and repeated failures in one session without exposing content", () => {
    const prompts = [10_000, 11_000, 12_000, 13_000, 22_000, 25_000, 30_000, 32_000, 35_000];
    const logs = prompts.map((prompt, index) =>
      log({
        request_id: `session-request-${index}`,
        session_id: "session-growing",
        prompt_tokens: prompt,
        completion_tokens: 100,
        total_tokens: prompt + 100,
        spend: index === 8 ? 5 : 1,
        startTime: `2026-12-10T08:0${index}:00Z`,
        endTime: `2026-12-10T08:0${index}:02Z`,
        status: index === 6 || index === 7 || index === 8 ? "failure" : "success",
      }),
    );

    const detail = summarizeSessionDetail(
      [
        page([
          ...logs.slice(0, 5),
          log({ request_id: "other-user", user: "user-2", session_id: "session-growing", spend: 999 }),
        ]),
        page([
          ...logs.slice(5),
          log({
            request_id: "other-period",
            session_id: "session-growing",
            startTime: "2026-04-30T08:00:00Z",
            spend: 999,
          }),
        ]),
      ],
      "session-growing",
      { userId: "user-1", period: { start_date: "2026-12-10", end_date: "2026-12-10" } },
    );

    expect(detail).toMatchObject({
      found: true,
      session_id: "session-growing",
      request_count: 9,
      spend_usd: 13,
      failure_count: 3,
      failure_rate: 0.3333,
    });
    expect(detail.flags.map(({ code }) => code)).toEqual(
      expect.arrayContaining(["context_growth", "elevated_failure_rate"]),
    );
    expect(detail.top_requests[0]).toMatchObject({ request_id: "session-request-8", spend_usd: 5 });
    expect(new Set(detail.timeline_sample.map(({ request_id }) => request_id)).size).toBe(
      detail.timeline_sample.length,
    );
    expect(JSON.stringify(detail).length).toBeLessThan(24_000);
    expect(JSON.stringify(detail)).not.toContain("private prompt");
  });
});
