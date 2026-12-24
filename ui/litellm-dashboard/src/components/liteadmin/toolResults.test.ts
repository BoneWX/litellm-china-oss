import { describe, expect, it } from "vitest";
import { generatedKey, projectToolResult } from "./toolResults";
import { WORKLOAD_EXCERPT_CHARACTERS } from "./workloadAnalysis";

describe("model result privacy", () => {
  it("preserves key policy and hashes while excluding credentials, raw keys and arbitrary metadata", () => {
    const hash = "a".repeat(64);
    const raw = {
      keys: [
        {
          token: hash,
          key: "sk-generated",
          key_alias: "alias for captured-token",
          max_budget: 50,
          models: ["model-1"],
          metadata: { private: "hidden" },
          config: { api_key: "provider-secret" },
        },
      ],
      total_count: 1,
    };
    expect(projectToolResult("key", raw, ["captured-token"])).toEqual({
      keys: [{ token: hash, key_alias: "alias for [redacted]", max_budget: 50, models: ["model-1"] }],
      total_count: 1,
    });
  });

  it.each(["token", "key_hash", "api_key"])("excludes a captured 64-character credential in %s", (field) => {
    const secret = "b".repeat(64);
    const raw = field === "api_key" ? [{ api_key: secret, total_cost: 20 }] : { [field]: secret, max_budget: 20 };
    expect(JSON.stringify(projectToolResult(field === "api_key" ? "spend" : "key", raw, [secret]))).not.toContain(
      secret,
    );
    expect(JSON.stringify(projectToolResult(field === "api_key" ? "spend" : "key", raw, [secret]))).toContain("20");
  });

  it("does not accept raw secrets where key hashes are expected", () => {
    const raw = { token: "sk-secret", key_hash: "other-secret", key_alias: "Bearer provider-secret sk-another-secret" };
    expect(projectToolResult("key", raw, [])).toEqual({
      token: undefined,
      key_hash: undefined,
      key_alias: "[redacted] [redacted]",
    });
  });

  it("keeps team membership and bounded policy details", () => {
    const raw = {
      team_info: {
        team_id: "team-1",
        team_alias: "Engineering",
        max_budget: 100,
        members_with_roles: [{ user_id: "user-1", role: "admin", password: "private" }],
        object_permission: { private: true },
      },
      keys: [{ token: "c".repeat(64), key_alias: "worker" }],
    };
    expect(projectToolResult("team", raw, [])).toEqual({
      team_info: {
        team_id: "team-1",
        team_alias: "Engineering",
        max_budget: 100,
        members_with_roles: [{ user_id: "user-1", role: "admin" }],
      },
      keys: [{ token: "c".repeat(64), key_alias: "worker" }],
    });
  });

  it("keeps budget pagination but drops returned links and arbitrary metadata", () => {
    const raw = {
      data: [{ budget_id: "budget-1", max_budget: 10, metadata: { api_key: "private" } }],
      meta: { page: 2, page_size: 10, total_count: 11, total_pages: 2, token: "private" },
      links: { next: "https://secret.example" },
    };
    expect(projectToolResult("budget", raw, [])).toEqual({
      data: [{ budget_id: "budget-1", max_budget: 10 }],
      meta: { page: 2, page_size: 10, total_count: 11, total_pages: 2 },
    });
  });

  it("projects spend breakdown metadata only into its numeric model fields", () => {
    const raw = [
      {
        group_by_day: "2031-05-01",
        teams: [
          {
            team_id: "team-1",
            team_name: "Engineering",
            total_spend: 25,
            metadata: [
              {
                model: "model-1",
                total_tokens: 30,
                spend: 25,
                headers: { Authorization: "private" },
                messages: ["private"],
              },
            ],
          },
        ],
      },
    ];
    expect(projectToolResult("spend", raw, [])).toEqual([
      {
        group_by_day: "2031-05-01",
        teams: [
          {
            team_id: "team-1",
            team_name: "Engineering",
            total_spend: 25,
            metadata: [{ model: "model-1", total_tokens: 30, spend: 25 }],
          },
        ],
      },
    ]);
  });

  it("retains operational log fields while excluding prompts, responses and errors", () => {
    const row = {
      request_id: "request-1",
      model: "model-1",
      status: "failure",
      spend: 0.01,
      total_tokens: 50,
      startTime: "2031-05-01T00:00:00Z",
      cache_hit: false,
      messages: ["private prompt"],
      response: "private response",
      metadata: { error_information: { error_message: "private error" } },
      proxy_server_request: { headers: { Authorization: "secret" } },
    };
    expect(projectToolResult("log", { data: [row], total: 1 }, [])).toEqual({
      data: [
        {
          request_id: "request-1",
          model: "model-1",
          status: "failure",
          spend: 0.01,
          total_tokens: 50,
          startTime: "2031-05-01T00:00:00Z",
          cache_hit: false,
        },
      ],
      total: 1,
    });
  });

  it.each(["team", "tag"])(
    "should aggregate all token counts across dates and %s usage without exposing private fields",
    (entity) => {
      const days = [
        {
          date: "2031-05-01",
          spend: 10,
          api_requests: 3,
          total_tokens: 50,
          prompt_tokens: 40,
          completion_tokens: 10,
          cache_read_input_tokens: 15,
          cache_creation_input_tokens: 5,
        },
        {
          date: "2031-05-02",
          spend: 20,
          api_requests: 4,
          total_tokens: 75,
          prompt_tokens: 60,
          completion_tokens: 15,
          cache_read_input_tokens: 20,
          cache_creation_input_tokens: 10,
        },
      ];
      const totals = {
        total_spend: 30,
        total_api_requests: 7,
        total_tokens: 125,
        total_prompt_tokens: 100,
        total_completion_tokens: 25,
        total_cache_read_input_tokens: 35,
        total_cache_creation_input_tokens: 15,
      };
      const raw = {
        metadata: { ...totals, secret: "private" },
        results: days.map(({ date, ...metrics }) => ({
          date,
          metrics,
          breakdown: {
            models: { "model captured-token": { metrics, messages: ["private prompt"] } },
            providers: { "provider captured-token": { metrics, messages: ["private prompt"] } },
            entities: {
              [`${entity} sk-secret`]: {
                metrics,
                metadata: { team_alias: "Team captured-token", secret: "private" },
              },
            },
            api_keys: { "sk-private-key": { metrics, metadata: { key_alias: "worker", raw_key: "private" } } },
          },
        })),
      };
      const combined = {
        spend: 30,
        api_requests: 7,
        total_tokens: 125,
        prompt_tokens: 100,
        completion_tokens: 25,
        cache_read_input_tokens: 35,
        cache_creation_input_tokens: 15,
      };
      const expected = {
        totals,
        daily: days,
        breakdown_limit: 20,
        top_models: [{ name: "model [redacted]", ...combined }],
        top_providers: [{ name: "provider [redacted]", ...combined }],
        top_entities: [{ name: `${entity} [redacted]`, alias: "Team [redacted]", ...combined }],
        top_api_keys: [{ name: "[redacted]", alias: "worker", ...combined }],
      };
      expect(projectToolResult("usage", raw, ["captured-token"])).toEqual(expected);
    },
  );

  it.each([undefined, null, 0])("should preserve zero or unavailable token counts reported as %s", (count) => {
    const tokens = {
      prompt_tokens: count,
      completion_tokens: count,
      cache_read_input_tokens: count,
      cache_creation_input_tokens: count,
    };
    const metrics = { spend: 0, api_requests: 0, total_tokens: 0, ...tokens };
    const metadata = {
      total_prompt_tokens: count,
      total_completion_tokens: count,
      total_cache_read_input_tokens: count,
      total_cache_creation_input_tokens: count,
    };
    const daily = ["2031-05-01", "2031-05-02"].map((date) => ({ date, ...metrics }));
    const raw = {
      metadata,
      results: daily.map(({ date }) => ({ date, metrics, breakdown: { models: { model: { metrics } } } })),
    };
    const expected = {
      totals: metadata,
      daily,
      breakdown_limit: 20,
      top_models: [
        {
          name: "model",
          ...metrics,
          prompt_tokens: count ?? undefined,
          completion_tokens: count ?? undefined,
          cache_read_input_tokens: count ?? undefined,
          cache_creation_input_tokens: count ?? undefined,
        },
      ],
      top_providers: [],
      top_entities: [],
      top_api_keys: [],
    };
    expect(projectToolResult("usage", raw, [])).toEqual(expected);
  });

  it("projects monthly usage comparisons without leaking raw daily rows or extra backend fields", () => {
    const raw = {
      scope: "user",
      user_id: "user-captured-token",
      period: { start_date: "2026-01-01", end_date: "2026-03-31", month_count: 3 },
      months: [
        {
          month: "2026-01",
          period_start: "2026-01-01",
          period_end: "2026-01-31",
          spend_usd: 15,
          spend_change_usd: null,
          spend_change_percent: null,
          api_requests: 15,
          request_change_percent: null,
          total_tokens: 150,
          token_change_percent: null,
          prompt_tokens: 120,
          completion_tokens: 30,
          cache_read_input_tokens: 50,
          cache_creation_input_tokens: 25,
          top_models: [
            {
              model: "alpha captured-token",
              spend_usd: 13,
              spend_share_percent: 86.67,
              spend_change_percent: null,
              api_requests: 13,
              request_change_percent: null,
              total_tokens: 130,
              token_change_percent: null,
            },
          ],
          raw_daily_rows: [{ prompt: "private prompt" }],
        },
      ],
      top_models: [
        {
          model: "alpha captured-token",
          spend_usd: 13,
          spend_share_percent: 86.67,
          api_requests: 13,
          total_tokens: 130,
          first_month: "2026-01",
          last_month: "2026-01",
          peak_spend_month: "2026-01",
          latest_month_spend_change_percent: null,
        },
      ],
      raw_prompts: ["private prompt"],
    };

    const projected = projectToolResult("monthly_usage", raw, ["captured-token"]);

    expect(JSON.stringify(projected)).not.toContain("captured-token");
    expect(JSON.stringify(projected)).not.toContain("private prompt");
    expect(projected).toMatchObject({
      scope: "user",
      user_id: "user-[redacted]",
      period: { month_count: 3 },
      months: [
        {
          month: "2026-01",
          spend_usd: 15,
          cache_creation_input_tokens: 25,
          top_models: [{ model: "alpha [redacted]" }],
        },
      ],
      top_models: [{ model: "alpha [redacted]", peak_spend_month: "2026-01" }],
    });
  });

  it("keeps a full 36-month comparison with long model names inside the tool result budget", () => {
    const months = Array.from({ length: 36 }, (_, index) => {
      const month = `${2024 + Math.floor(index / 12)}-${String((index % 12) + 1).padStart(2, "0")}`;
      const totalTokens = 1_234_567_890 + index * 98_765;
      return {
        month,
        period_start: `${month}-01`,
        period_end: `${month}-28`,
        spend_usd: 12_345.678901 + index * 321.456789,
        spend_change_usd: index === 0 ? null : 321.456789,
        spend_change_percent: index === 0 ? null : 12.34,
        api_requests: 987_654 + index * 123,
        request_change_percent: index === 0 ? null : 3.21,
        total_tokens: totalTokens,
        token_change_percent: index === 0 ? null : 8.76,
        prompt_tokens: Math.round(totalTokens * 0.82),
        completion_tokens: Math.round(totalTokens * 0.18),
        cache_read_input_tokens: 456_789_012 + index * 345,
        cache_creation_input_tokens: 123_456_789 + index * 234,
        top_models: Array.from({ length: 3 }, (_, modelIndex) => ({
          model: `model-${modelIndex}-${"x".repeat(240)}`,
          spend_usd: 4_000.123456 + modelIndex * 100,
          spend_share_percent: 33.33,
          spend_change_percent: 5.43,
          api_requests: 321_000 + modelIndex,
          request_change_percent: 2.1,
          total_tokens: 400_000_000 + modelIndex,
          token_change_percent: 6.54,
        })),
      };
    });
    const topModels = Array.from({ length: 6 }, (_, index) => ({
      model: `model-${index}-${"x".repeat(240)}`,
      spend_usd: 123_456.789012 - index,
      spend_share_percent: 16.67,
      api_requests: 5_432_100 - index,
      total_tokens: 6_000_000_000 - index,
      first_month: "2024-01",
      last_month: "2026-12",
      peak_spend_month: "2026-12",
      latest_month_spend_change_percent: 12.34,
    }));

    const projected = projectToolResult(
      "monthly_usage",
      {
        scope: "gateway",
        user_id: null,
        period: { start_date: "2024-01-01", end_date: "2026-12-31", month_count: 36 },
        months,
        top_models: topModels,
      },
      [],
    ) as {
      notice?: string;
      months?: Array<{ top_models: Array<{ model: string }> }>;
      top_models?: Array<{ model: string }>;
    };

    expect(projected.notice).toBeUndefined();
    expect(projected.months).toHaveLength(36);
    expect(projected.months?.[0].top_models.map((model) => model.model.length)).toEqual([200, 200, 200]);
    expect(projected.months?.[0].top_models[0].model).toMatch(/^model-0-/);
    expect(projected.top_models).toHaveLength(6);
    expect(JSON.stringify(projected).length).toBeLessThanOrEqual(64_000);
  });

  it.each([0, 1, 2])(
    "should leave partially reported token counts unavailable when day %s omits them",
    (missingDay) => {
      const metrics = { spend: 1, api_requests: 1, total_tokens: 20 };
      const tokens = {
        prompt_tokens: 15,
        completion_tokens: 5,
        cache_read_input_tokens: 6,
        cache_creation_input_tokens: 2,
      };
      const raw = {
        results: Array.from({ length: 3 }, (_, index) => {
          const dayMetrics = index === missingDay ? metrics : { ...metrics, ...tokens };
          return {
            date: `2031-05-0${index + 1}`,
            metrics: dayMetrics,
            breakdown: { models: { model: { metrics: dayMetrics } }, entities: { entity: { metrics: dayMetrics } } },
          };
        }),
      };
      const result = projectToolResult("usage", raw, []);
      expect(result).toHaveProperty("top_models", [{ name: "model", spend: 3, api_requests: 3, total_tokens: 60 }]);
      expect(result).toHaveProperty("top_entities", [{ name: "entity", spend: 3, api_requests: 3, total_tokens: 60 }]);
      expect(result).toHaveProperty("totals", undefined);
    },
  );

  it("should bound usage breakdowns after ranking while keeping complete totals", () => {
    const metrics = {
      spend: 300,
      api_requests: 30,
      total_tokens: 900,
      prompt_tokens: 700,
      completion_tokens: 200,
      cache_read_input_tokens: 250,
      cache_creation_input_tokens: 100,
    };
    const result = projectToolResult(
      "usage",
      {
        metadata: { total_spend: metrics.spend },
        results: [
          {
            date: "2031-05-01",
            metrics,
            breakdown: {
              providers: Object.fromEntries(
                Array.from({ length: 30 }, (_, index) => [
                  `provider-${index}`,
                  { metrics: { ...metrics, spend: index } },
                ]),
              ),
            },
          },
        ],
      },
      [],
    );
    expect(result).toMatchObject({ totals: { total_spend: 300 }, daily: [{ ...metrics }], breakdown_limit: 20 });
    expect(result).toHaveProperty(
      "top_providers",
      Array.from({ length: 20 }, (_, index) => ({
        name: `provider-${29 - index}`,
        ...metrics,
        spend: 29 - index,
      })),
    );
  });

  it("should keep the usage output size limit when token breakdowns enlarge the response", () => {
    const raw = {
      results: Array.from({ length: 200 }, () => ({
        date: "2031-05-01",
        metrics: {
          spend: 1,
          api_requests: 1,
          total_tokens: 20,
          prompt_tokens: 15,
          completion_tokens: 5,
          cache_read_input_tokens: 6,
          cache_creation_input_tokens: 2,
        },
      })),
    };
    expect(projectToolResult("usage", raw, [])).toEqual({
      notice: "The result is too large to summarize safely. Use a smaller page or narrower filters.",
    });
  });

  it("bounds list and string sizes and rejects results that exceed the overall output budget", () => {
    const raw = {
      users: Array.from({ length: 80 }, (_, index) => ({ user_id: String(index), user_alias: "x".repeat(800) })),
    };
    const result = projectToolResult("user", raw, []) as { users: { user_id: string; user_alias: string }[] };
    expect(result.users).toHaveLength(50);
    expect(result.users[0].user_alias).toHaveLength(400);
    const huge = {
      data: Array.from({ length: 50 }, () => ({
        request_id: "x".repeat(400),
        model: "y".repeat(400),
        user: "z".repeat(400),
      })),
    };
    expect(projectToolResult("log", huge, [])).toEqual({
      notice: "The result is too large to summarize safely. Use a smaller page or narrower filters.",
    });
  });

  it("returns an actionable result when the gateway shape cannot be projected", () => {
    expect(projectToolResult("log", [{ request_id: "request-1" }], [])).toEqual({
      notice: "The gateway returned an unsupported result shape. Open the resource to inspect it.",
    });
  });

  it("should recursively redact and bound analysis strings", () => {
    const result = projectToolResult(
      "analysis",
      {
        session_id: "session-sk-very-secret",
        nested: { note: "Bearer private-token", long_value: "x".repeat(500) },
        values: ["secret-session-value"],
      },
      ["secret-session-value"],
    );

    expect(result).toEqual({
      session_id: "session-[redacted]",
      nested: { note: "[redacted]", long_value: "x".repeat(400) },
      values: ["[redacted]"],
    });
  });

  it("keeps bounded workload excerpts while redacting secrets and excluding unapproved content", () => {
    const excerpt = `请处理 sk-secret 和 captured-token\n${"x".repeat(1_200)}`;
    const noScopeLimitation =
      "No business scope was supplied, so explain the observed work and likely cost drivers without judging whether it was authorized.";
    const raw = {
      user_id: "user-1",
      period: { start_date: "2031-05-01", end_date: "2031-05-02" },
      requested_session_id: null,
      requested_session_found: null,
      business_scope: "只做 billing 开发，密钥 sk-secret",
      scope_provided: true,
      sampling: {
        sessions_discovered: 1,
        sessions_sampled: 1,
        requests_sampled: 1,
        requests_with_user_messages: 1,
        requests_without_recorded_content: 0,
        request_details_unavailable: 0,
        session_results_truncated: false,
        request_scan_truncated_sessions: 0,
      },
      sessions: [
        {
          session_id: "session-1",
          spend_usd: 20,
          request_count: 4,
          average_prompt_tokens: 30_000,
          models: ["deepseek-flash"],
          candidate_requests_scanned: 1,
          candidate_requests_truncated: false,
          request_samples: [
            {
              request_id: "request-1",
              start_time: "2031-05-01T08:00:00Z",
              model: "deepseek-flash",
              provider: "deepseek",
              session_id: "session-1",
              status: "success",
              spend_usd: 8,
              total_tokens: 1_000,
              prompt_tokens: 900,
              completion_tokens: 100,
              input_output_ratio: 9,
              cache_hit: false,
              duration_ms: 1_000,
              sample_reasons: ["highest_spend", "latest_sampled"],
              content_status: "recorded",
              user_message_count: 2,
              omitted_user_messages: 1,
              user_messages: [
                {
                  selection: "latest",
                  text: excerpt,
                  original_characters: excerpt.length,
                  truncated: true,
                },
              ],
              system_message: "private system text",
              response: "private response text",
            },
          ],
          raw_messages: ["private raw message"],
        },
      ],
      limitations: [noScopeLimitation],
      response: "private top-level response",
    };

    const result = projectToolResult("workload", raw, ["captured-token"]) as {
      business_scope: string;
      limitations: string[];
      sessions: { request_samples: { user_messages: { text: string }[]; [key: string]: unknown }[] }[];
    };
    const sample = result.sessions[0].request_samples[0];
    const serialized = JSON.stringify(result);

    expect(result.business_scope).toBe("只做 billing 开发，密钥 [redacted]");
    expect(result.limitations).toEqual([noScopeLimitation]);
    expect(sample.user_messages[0].text).toContain("[redacted]");
    expect(sample.user_messages[0].text.length).toBeLessThanOrEqual(WORKLOAD_EXCERPT_CHARACTERS);
    expect(serialized).not.toContain("captured-token");
    expect(serialized).not.toContain("private system text");
    expect(serialized).not.toContain("private response text");
    expect(serialized).not.toContain("private raw message");
    expect(sample).not.toHaveProperty("system_message");
    expect(sample).not.toHaveProperty("response");
  });

  it("keeps the maximum workload projection below the model result size limit", () => {
    const sessionId = (session: number) => `session-${session}-${"s".repeat(200)}`.slice(0, 200);
    const requestId = (session: number, request: number) =>
      `request-${session}-${request}-${"i".repeat(200)}`.slice(0, 200);
    const sample = (session: number, request: number) => ({
      request_id: requestId(session, request),
      start_time: "2031-05-01T08:00:00Z",
      model: `model-${"m".repeat(200)}`,
      provider: `provider-${"p".repeat(200)}`,
      session_id: sessionId(session),
      status: "success",
      spend_usd: 8,
      total_tokens: 1_000,
      prompt_tokens: 900,
      completion_tokens: 100,
      input_output_ratio: 9,
      cache_hit: false,
      duration_ms: 1_000,
      sample_reasons: ["highest_spend", "earliest_sampled", "latest_sampled"],
      content_status: "recorded",
      user_message_count: 2,
      omitted_user_messages: 0,
      user_messages: [
        { selection: "longest", text: "a".repeat(2_000), original_characters: 2_000, truncated: true },
        { selection: "latest", text: "b".repeat(2_000), original_characters: 2_000, truncated: true },
      ],
    });
    const raw = {
      user_id: "user-1",
      period: { start_date: "2031-05-01", end_date: "2031-05-02" },
      requested_session_id: sessionId(0),
      requested_session_found: true,
      business_scope: "s".repeat(5_000),
      scope_provided: true,
      sampling: {
        sessions_discovered: 100,
        sessions_sampled: 3,
        requests_sampled: 9,
        requests_with_user_messages: 9,
        requests_without_recorded_content: 0,
        request_details_unavailable: 0,
        session_results_truncated: true,
        request_scan_truncated_sessions: 3,
      },
      sessions: Array.from({ length: 3 }, (_, session) => ({
        session_id: sessionId(session),
        spend_usd: 50,
        request_count: 100,
        average_prompt_tokens: 400_000,
        models: Array.from({ length: 20 }, () => `model-${"m".repeat(200)}`),
        candidate_requests_scanned: 100,
        candidate_requests_truncated: true,
        request_samples: Array.from({ length: 3 }, (_, request) => sample(session, request)),
      })),
      limitations: Array.from({ length: 10 }, (_, index) => `limitation-${index}-${"l".repeat(500)}`),
    };

    const result = projectToolResult("workload", raw, []) as {
      requested_session_id: string;
      sessions: { session_id: string; request_samples: { request_id: string }[] }[];
    };

    expect(result).not.toHaveProperty("notice");
    expect(result.requested_session_id).toBe(sessionId(0));
    expect(result.sessions[0].session_id).toBe(sessionId(0));
    expect(result.sessions[0].request_samples[0].request_id).toBe(requestId(0, 0));
    expect(JSON.stringify(result).length).toBeLessThan(24_000);
  });

  it("extracts a generated key only from the explicit response field", () => {
    expect(generatedKey({ key: "private-generated-value", metadata: { key: "other" } })).toBe(
      "private-generated-value",
    );
    expect(generatedKey({ metadata: { key: "other" } })).toBeUndefined();
    expect(generatedKey({ key: "" })).toBeUndefined();
  });
});
