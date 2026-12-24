import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { ChatCompletion, ChatCompletionCreateParamsNonStreaming } from "openai/resources/chat/completions";
import { createGatewayClient } from "@/components/llm_calls/gateway_client";
import { registerAuthHeaderNameGetter } from "@/lib/http/runtime";
import {
  getPreferredLiteAdminModel,
  MAX_INPUT_LENGTH,
  resolveInferenceTarget,
  runLiteAdmin,
  type LiteAdminOptions,
} from "./agent";
import type { ActionResult, LiteAdminAction } from "./operations";
import { getAriaToolCatalog } from "./toolCatalog";

const { managementFetch } = vi.hoisted(() => ({ managementFetch: vi.fn<typeof fetch>() }));
vi.mock("@/components/networking", async () => {
  const { createApiClient } = await import("@/lib/http/client");
  const { getAuthHeaderName } = await import("@/lib/http/runtime");
  const getProxyBaseUrl = () => "https://management.example/root";
  return {
    getProxyBaseUrl,
    apiClient: createApiClient({ getBaseUrl: getProxyBaseUrl, getAuthHeaderName, fetchImpl: managementFetch }),
  };
});

const json = (value: unknown, status = 200) =>
  new Response(JSON.stringify(value), { status, headers: { "Content-Type": "application/json" } });
const keyHash = "a".repeat(64);
const limits = { max_budget: null, budget_duration: null, rpm_limit: null, tpm_limit: null };
const keyFields = {
  key_alias: "New key",
  team_id: null,
  user_id: null,
  models: null,
  ...limits,
  budget_id: null,
  duration: null,
};
const teamFields = { team_alias: "Engineering", organization_id: null, models: null, ...limits };
const userFields = {
  user_email: "admin@example.com",
  user_alias: null,
  user_role: "internal_user",
  models: null,
  ...limits,
};
const pages = { page: 1, page_size: 20, search: null };
const teamsArgs = { ...pages, organization_id: null };
const dates = { start_date: "2031-05-01", end_date: "2031-05-02" };
const monthlyComparison = (scope: "gateway" | "user" = "gateway", userId: string | null = null) => ({
  scope,
  user_id: userId,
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
      top_models: [
        {
          model: "alpha",
          spend_usd: 13,
          spend_share_percent: 86.67,
          spend_change_percent: null,
          api_requests: 13,
          request_change_percent: null,
          total_tokens: 130,
          token_change_percent: null,
        },
      ],
    },
  ],
  top_models: [
    {
      model: "alpha",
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
});
const call = (name: string, args: unknown, id = "call") => ({
  id,
  type: "function" as const,
  function: { name, arguments: JSON.stringify(args) },
});
const analysisLog = (requestId: string, overrides: Record<string, unknown> = {}) => ({
  request_id: requestId,
  model: "deepseek-flash",
  model_id: "model-id",
  custom_llm_provider: "openai",
  user: "user-1",
  session_id: "session-1",
  call_type: "chat",
  status: "success",
  spend: 2,
  total_tokens: 1_100,
  prompt_tokens: 1_000,
  completion_tokens: 100,
  startTime: "2031-05-01T08:00:00Z",
  endTime: "2031-05-01T08:00:01Z",
  request_duration_ms: 1_000,
  ttft_ms: 100,
  cache_hit: false,
  session_total_count: 2,
  session_total_spend: 4,
  session_total_prompt_tokens: 2_000,
  session_total_completion_tokens: 200,
  session_total_tokens: 2_200,
  session_cache_hit_count: 1,
  ...overrides,
});
const completion = (
  calls: ReturnType<typeof call>[] = [],
  content: string | null = calls.length ? null : "Done",
): ChatCompletion => ({
  id: "completion",
  object: "chat.completion",
  created: 0,
  model: "selected-model",
  choices: [
    {
      index: 0,
      logprobs: null,
      finish_reason: calls.length ? "tool_calls" : "stop",
      message: { role: "assistant", refusal: null, content, tool_calls: calls },
    },
  ],
});

type ModelResponse = ChatCompletion | ((request: ChatCompletionCreateParamsNonStreaming) => ChatCompletion);

function transport(responses: ModelResponse[], statuses: number | readonly number[] = 200) {
  const requests: ChatCompletionCreateParamsNonStreaming[] = [];
  const fetchImpl = vi.fn(async (_url: RequestInfo | URL, init?: RequestInit) => {
    requests.push(JSON.parse(String(init?.body)) as ChatCompletionCreateParamsNonStreaming);
    const response = responses[requests.length - 1];
    if (!response) throw new Error("Unexpected model request");
    const result = typeof response === "function" ? response(requests[requests.length - 1]) : response;
    return json(result, typeof statuses === "number" ? statuses : statuses[requests.length - 1]);
  });
  return {
    requests,
    fetchImpl,
    client: createGatewayClient({
      accessToken: "test-session",
      baseURL: "https://inference.example",
      fetch: fetchImpl,
    }),
  };
}

function chartSourceId(request: ChatCompletionCreateParamsNonStreaming): string {
  const message = request.messages.at(-1);
  expect(message?.role).toBe("tool");
  const result: Record<string, unknown> = JSON.parse(String(message?.content));
  if (typeof result.source_id !== "string") throw new Error("Usage lookup did not return a chart source");
  return result.source_id;
}

const options = (licensed = true) =>
  ({
    access: { mode: "admin", licensed } as const,
    model: "selected-model",
    accessToken: "test-session",
    inferenceBaseUrl: "https://inference.example",
    messages: [{ role: "user" as const, content: "Check the team budget" }],
    signal: new AbortController().signal,
    assertCurrent: vi.fn<() => void>(),
    confirm: vi.fn(async (_action: LiteAdminAction) => true),
    onResult: vi.fn<(action: LiteAdminAction, result: ActionResult) => void>(),
    onMessage: vi.fn<(message: string) => void>(),
    onChart: vi.fn<LiteAdminOptions["onChart"]>(),
  }) satisfies LiteAdminOptions;

function deferred<Value>() {
  return Promise.withResolvers<Value>();
}

beforeEach(() => {
  vi.clearAllMocks();
  managementFetch.mockImplementation(async () =>
    json({ team_id: "team-1", team_alias: "Engineering", max_budget: 100 }),
  );
});
afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
  registerAuthHeaderNameGetter(() => "Authorization");
});

describe("fixed management operations", () => {
  const cases: readonly [string, string, "GET" | "POST", Record<string, unknown>, boolean][] = [
    ["keys_list", "/key/list", "GET", { ...pages, team_id: null, user_id: null }, false],
    ["key_info", "/key/info", "GET", { key: keyHash }, false],
    ["key_create", "/key/generate", "POST", keyFields, true],
    ["key_update", "/key/update", "POST", { ...keyFields, key: keyHash }, true],
    ["key_detach_from_team", "/key/update", "POST", { key: keyHash }, true],
    ["key_delete", "/key/delete", "POST", { keys: [keyHash] }, true],
    ["key_block", "/key/block", "POST", { key: keyHash }, true],
    ["key_unblock", "/key/unblock", "POST", { key: keyHash }, true],
    ["teams_list", "/v2/team/list", "GET", teamsArgs, false],
    ["team_info", "/team/info", "GET", { team_id: "team-1" }, false],
    ["team_create", "/team/new", "POST", teamFields, true],
    ["team_update", "/team/update", "POST", { ...teamFields, team_id: "team-1" }, true],
    ["team_delete", "/team/delete", "POST", { team_ids: ["team-1"] }, true],
    [
      "team_member_add",
      "/team/member_add",
      "POST",
      {
        team_id: "team-1",
        member: { user_id: "user-1", role: "user" },
        max_budget_in_team: null,
        budget_duration: null,
      },
      true,
    ],
    [
      "team_member_update",
      "/team/member_update",
      "POST",
      {
        team_id: "team-1",
        user_id: "user-1",
        role: "admin",
        max_budget_in_team: null,
        budget_duration: null,
        rpm_limit: null,
        tpm_limit: null,
      },
      true,
    ],
    ["team_member_delete", "/team/member_delete", "POST", { team_id: "team-1", user_id: "user-1" }, true],
    ["users_list", "/user/list", "GET", pages, false],
    ["user_info", "/v2/user/info", "GET", { user_id: "user-1" }, false],
    ["user_create", "/user/new", "POST", { ...userFields, user_id: null }, true],
    ["user_update", "/user/update", "POST", { ...userFields, user_id: "user-1" }, true],
    ["user_delete", "/user/delete", "POST", { user_ids: ["user-1"] }, true],
    ["budgets_list", "/management/v1/budgets", "GET", pages, false],
    ["budget_info", "/budget/info", "POST", { budgets: ["budget-1"] }, false],
    ["budget_create", "/budget/new", "POST", { ...limits, budget_id: null }, true],
    ["budget_update", "/budget/update", "POST", { ...limits, budget_id: "budget-1" }, true],
    ["budget_delete", "/budget/delete", "POST", { id: "budget-1" }, true],
    [
      "spend_report",
      "/global/spend/report",
      "GET",
      { ...dates, group_by: "team", api_key: null, team_id: null, internal_user_id: null, customer_id: null },
      false,
    ],
    ["team_spend_report", "/team/spend/report", "GET", { ...dates, team_id: "team-1" }, false],
    ["key_spend_report", "/key/spend/report", "GET", { ...dates, api_key: keyHash }, false],
    ["get_usage_data", "/user/daily/activity/aggregated", "GET", { ...dates, user_id: null }, false],
    ["get_monthly_usage_comparison", "/aria/usage/monthly-comparison", "GET", { ...dates, user_id: null }, false],
    ["get_team_usage_data", "/team/daily/activity/aggregated", "GET", { ...dates, team_ids: "team-1,team-2" }, false],
    ["get_tag_usage_data", "/tag/daily/activity/aggregated", "GET", { ...dates, tags: "production,feature-a" }, false],
    [
      "request_logs",
      "/spend/logs/ui",
      "GET",
      {
        ...dates,
        page: 1,
        page_size: 20,
        request_id: null,
        team_id: null,
        user_id: null,
        model: null,
        status_filter: "failure",
      },
      false,
    ],
  ];

  const routeCases = cases.map(([name, path, method, args, write]) => ({ name, path, method, args, write }));
  it.each(routeCases)(
    "$name uses its existing gateway route and session",
    async ({ name, path, method, args, write }) => {
      registerAuthHeaderNameGetter(() => "x-admin-session");
      const input = options();
      const model = transport([completion([call(name, args)]), completion()]);

      await runLiteAdmin(input, model.client);

      expect(managementFetch).toHaveBeenCalledTimes(1);
      const [url, init] = managementFetch.mock.calls[0];
      expect(new URL(String(url)).pathname).toBe(`/root${path}`);
      expect(new URL(String(url)).origin).toBe("https://management.example");
      expect(init?.method).toBe(method);
      expect(init?.signal).toBe(input.signal);
      expect(new Headers(init?.headers).get("x-admin-session")).toBe(`Bearer ${input.accessToken}`);
      expect(input.confirm).toHaveBeenCalledTimes(write ? 1 : 0);
      expect(input.onResult).toHaveBeenCalledTimes(write ? 1 : 0);
      if (write) {
        const action = input.confirm.mock.calls[0][0];
        expect(action.destructive).toBe(name.endsWith("_delete"));
        expect(action.arguments).toEqual(JSON.parse(String(init?.body)));
        expect(input.onResult).toHaveBeenCalledWith(action, { status: "completed" });
      }
      expect(input.onMessage).toHaveBeenCalledExactlyOnceWith("Done");
    },
  );

  it("moves a key to a team without clearing untouched policy and never creates a key with a new user", async () => {
    const update = { ...keyFields, key: keyHash, key_alias: null, team_id: "new-team" };
    const model = transport([
      completion([call("key_update", update, "key"), call("user_create", { ...userFields, user_id: null }, "user")]),
      completion(),
    ]);
    await runLiteAdmin(options(), model.client);
    expect(JSON.parse(String(managementFetch.mock.calls[0][1]?.body))).toEqual({ key: keyHash, team_id: "new-team" });
    expect(JSON.parse(String(managementFetch.mock.calls[1][1]?.body))).toEqual({
      user_email: "admin@example.com",
      user_role: "internal_user",
      auto_create_key: false,
    });
  });

  it.each([true, false])("detaches only the team after approval=%s", async (approved) => {
    const input = options();
    input.confirm.mockResolvedValue(approved);
    const model = transport([completion([call("key_detach_from_team", { key: keyHash })]), completion()]);
    const running = runLiteAdmin(input, model.client);
    if (approved) {
      await running;
      expect(JSON.parse(String(managementFetch.mock.calls[0][1]?.body))).toEqual({ key: keyHash, team_id: null });
    } else {
      await expect(running).rejects.toThrow("Action cancelled");
      expect(managementFetch).not.toHaveBeenCalled();
    }
    expect(input.confirm).toHaveBeenCalledExactlyOnceWith(
      expect.objectContaining({
        name: "key_detach_from_team",
        arguments: { key: keyHash, team_id: null },
        destructive: false,
      }),
    );
  });

  it("bounds team keys and forwards user searches through their actual endpoint parameters", async () => {
    const model = transport([
      completion([
        call("team_info", { team_id: "team-1" }, "team"),
        call("users_list", { ...pages, search: "admin@example.com" }, "users"),
      ]),
      completion(),
    ]);
    await runLiteAdmin(options(), model.client);
    expect(new URL(String(managementFetch.mock.calls[0][0])).searchParams.get("key_limit")).toBe("20");
    expect(new URL(String(managementFetch.mock.calls[1][0])).searchParams.get("search")).toBe("admin@example.com");
  });

  it.each([
    ["get_usage_data", "user_id", "user-1"],
    ["get_team_usage_data", "team_ids", "team-1,team-2"],
    ["get_tag_usage_data", "tags", "production,feature-a"],
  ])(
    "should return model, provider and entity usage through %s in the shared conversation",
    async (name, filter, value) => {
      const metrics = { spend: 12, api_requests: 30, total_tokens: 800 };
      managementFetch.mockImplementation(async () =>
        json({
          results: [
            {
              date: dates.start_date,
              metrics,
              breakdown: {
                models: { "chat-model": { metrics } },
                providers: { "model-provider": { metrics } },
                entities: { production: { metrics } },
              },
            },
          ],
          metadata: { total_spend: 12, total_api_requests: 30, total_tokens: 800 },
        }),
      );
      const model = transport([completion([call(name, { ...dates, [filter]: value })]), completion()]);
      const input = options();
      await runLiteAdmin(input, model.client);

      const query = new URL(String(managementFetch.mock.calls[0][0])).searchParams;
      expect(query.get(filter)).toBe(value);
      expect(query.get("start_date")).toBe(dates.start_date);
      expect(query.get("end_date")).toBe(dates.end_date);
      expect(query.get("api_key_limit")).toBe("20");
      const result = model.requests[1].messages.at(-1);
      expect(result?.role).toBe("tool");
      const expectedResult = {
        operation: name,
        success: true,
        source_id: expect.any(String),
        result: {
          totals: { total_spend: 12, total_api_requests: 30, total_tokens: 800 },
          daily: [{ date: dates.start_date, ...metrics }],
          breakdown_limit: 20,
          top_models: [{ name: "chat-model", ...metrics }],
          top_providers: [{ name: "model-provider", ...metrics }],
          top_entities: [{ name: "production", ...metrics }],
          top_api_keys: [],
        },
      };
      expect(JSON.parse(String(result?.content))).toEqual(expectedResult);
      expect(input.confirm).not.toHaveBeenCalled();
    },
  );

  it("should abort a usage lookup without sending its result back to the model", async () => {
    const controller = new AbortController();
    const requested = deferred<void>();
    const response = deferred<Response>();
    managementFetch.mockImplementation(async () => {
      requested.resolve();
      return response.promise;
    });
    const model = transport([completion([call("get_tag_usage_data", { ...dates, tags: null })])]);
    const input = { ...options(), signal: controller.signal };
    const running = runLiteAdmin(input, model.client);
    const rejected = expect(running).rejects.toBeInstanceOf(Error);
    await requested.promise;
    expect(managementFetch.mock.calls[0][1]?.signal).toBe(controller.signal);
    controller.abort();
    response.resolve(json({ results: [] }));
    await rejected;
    expect(model.requests).toHaveLength(1);
    expect(input.onMessage).not.toHaveBeenCalled();
    expect(input.confirm).not.toHaveBeenCalled();
  });

  it("provides strict JSON schemas for nullable and transformed tool arguments", async () => {
    const model = transport([completion()]);
    await runLiteAdmin(options(), model.client);
    const tools = model.requests[0].tools!.filter((tool) => tool.type === "function");
    for (const tool of tools) expect(tool.function.strict).toBe(true);
    const createUser = tools.find((tool) => tool.function.name === "user_create")!;
    const expectedSchema = {
      type: "object",
      additionalProperties: false,
      required: expect.arrayContaining(["user_id", "user_email", "models", "max_budget"]),
      properties: { user_id: { anyOf: [{ type: "string" }, { type: "null" }] } },
    };
    expect(createUser.function.parameters).toMatchObject(expectedSchema);
    expect(tools.find((tool) => tool.function.name === "team_member_add")?.function.parameters).toMatchObject({
      properties: { member: { type: "object", additionalProperties: false, required: ["user_id", "role"] } },
    });
  });

  it.each([
    ["arbitrary_request", { url: "https://other.example", token: "secret" }],
    ["key_delete", { keys: ["sk-raw-secret"] }],
    ["teams_list", { ...teamsArgs, page_size: 10000 }],
    ["team_info", { team_id: "team-1", url: "https://other.example" }],
    ["team_spend_report", { ...dates, start_date: "2031-05-03", team_id: "team-1" }],
    ["team_spend_report", { ...dates, end_date: "2033-05-01", team_id: "team-1" }],
  ])("rejects invalid %s arguments before review or management dispatch", async (name, args) => {
    const input = options();
    const model = transport([completion([call(String(name), args)]), completion()]);
    await runLiteAdmin(input, model.client);
    expect(managementFetch).not.toHaveBeenCalled();
    expect(input.confirm).not.toHaveBeenCalled();
    expect(input.onResult).not.toHaveBeenCalled();
  });
});

describe("Aria cost analysis tools", () => {
  it.each([false, true])(
    "should advertise exactly the tools shown in the administrator catalog when licensed is %s",
    async (licensed) => {
      const input = options(licensed);
      const model = transport([completion()]);

      await runLiteAdmin(input, model.client);

      const names = model.requests[0].tools
        ?.filter((tool) => tool.type === "function")
        .map((tool) => tool.function.name)
        .toSorted();
      expect(names).toEqual(
        getAriaToolCatalog({ mode: "admin", licensed })
          .map(({ name }) => name)
          .toSorted(),
      );
    },
  );

  it("should analyze a user's spending through bounded metadata endpoints", async () => {
    const usage = (spend: number) => ({
      results: [
        {
          date: dates.start_date,
          metrics: {
            spend,
            api_requests: 2,
            total_tokens: 2_200,
            prompt_tokens: 2_000,
            completion_tokens: 200,
            cache_read_input_tokens: 100,
            cache_creation_input_tokens: 0,
          },
        },
      ],
      metadata: {
        total_spend: spend,
        total_api_requests: 2,
        total_tokens: 2_200,
        total_prompt_tokens: 2_000,
        total_completion_tokens: 200,
        total_cache_read_input_tokens: 100,
        total_cache_creation_input_tokens: 0,
        total_successful_requests: 2,
        total_failed_requests: 0,
      },
    });
    const logs = {
      data: [
        analysisLog("request-1", { prompt_tokens: 120_000, completion_tokens: 1_000, total_tokens: 121_000 }),
        analysisLog("request-2", {
          model: "deepseek/deepseek-flash",
          custom_llm_provider: "deepseek",
          session_id: "session-2",
        }),
      ],
      total: 2,
      page: 1,
      page_size: 100,
      total_pages: 1,
    };
    managementFetch.mockImplementation(async (input) => {
      const url = new URL(String(input));
      if (url.pathname.endsWith("/user/daily/activity/aggregated")) {
        return json(usage(url.searchParams.get("start_date") === dates.start_date ? 20 : 10));
      }
      if (url.pathname.endsWith("/spend/logs/ui")) return json(logs);
      throw new Error(`Unexpected request: ${url}`);
    });
    const model = transport([
      completion([call("analyze_user_spend_anomalies", { ...dates, user_id: "user-1" })]),
      completion(),
    ]);

    await runLiteAdmin(options(), model.client);

    expect(managementFetch).toHaveBeenCalledTimes(6);
    const urls = managementFetch.mock.calls.map(([input]) => new URL(String(input)));
    expect(urls.filter(({ pathname }) => pathname.endsWith("/user/daily/activity/aggregated"))).toHaveLength(2);
    expect(urls.find(({ searchParams }) => searchParams.get("sort_by") === "spend")?.searchParams.get("user_id")).toBe(
      "user-1",
    );
    expect(
      urls.find(({ searchParams }) => searchParams.get("sort_by") === "total_tokens")?.searchParams.get("page_size"),
    ).toBe("100");
    expect(urls.find(({ searchParams }) => searchParams.get("sort_by") === "spend")?.searchParams.get("end_date")).toBe(
      `${dates.end_date} 23:59:59.999999`,
    );
    expect(urls.find(({ searchParams }) => searchParams.get("model") === "unknown-model")).toBeDefined();
    const result = JSON.parse(String(model.requests[1].messages.at(-1)?.content));
    expect(result).toMatchObject({
      operation: "analyze_user_spend_anomalies",
      success: true,
      result: {
        user_id: "user-1",
        spend_change_percent: 100,
        limitations: expect.any(Array),
      },
    });
    expect(JSON.stringify(result)).not.toContain("messages");
  });

  it("should rank expensive sessions without exposing prompts or responses", async () => {
    managementFetch.mockImplementation(async (input) => {
      const url = new URL(String(input));
      const page = Number(url.searchParams.get("page"));
      return json({
        data: [
          analysisLog(`request-${page}`, {
            session_id: `session-${page}`,
            spend: page * 10,
            session_total_spend: page * 10,
          }),
        ],
        total: 2,
        page,
        page_size: 200,
        total_pages: 2,
      });
    });
    const model = transport([
      completion([call("get_session_cost_summary", { ...dates, user_id: "user-1", session_id: null })]),
      completion(),
    ]);

    await runLiteAdmin(options(), model.client);

    expect(managementFetch).toHaveBeenCalledTimes(2);
    const firstQuery = new URL(String(managementFetch.mock.calls[0][0])).searchParams;
    expect(firstQuery.get("group_by_session")).toBe("true");
    expect(firstQuery.get("scope_session_totals")).toBe("true");
    expect(firstQuery.get("require_session_id")).toBe("true");
    expect(firstQuery.get("sort_by")).toBe("startTime");
    expect(firstQuery.get("page_size")).toBe("200");
    const result = JSON.parse(String(model.requests[1].messages.at(-1)?.content));
    expect(result.result).toMatchObject({
      user_id: "user-1",
      sessions_scanned: 2,
      results_truncated: false,
      top_sessions: [
        { session_id: "session-2", spend_usd: 20 },
        { session_id: "session-1", spend_usd: 10 },
      ],
    });
  });

  it("should inspect one exact session in chronological order", async () => {
    managementFetch.mockImplementation(async () =>
      json({
        data: [
          analysisLog("request-2", {
            session_id: "session-1",
            startTime: "2031-05-01T09:00:00Z",
            prompt_tokens: 20_000,
          }),
          analysisLog("request-1", {
            session_id: "session-1",
            startTime: "2031-05-01T08:00:00Z",
          }),
        ],
        total: 700,
        page: 1,
        page_size: 100,
        total_pages: 7,
        summary: {
          request_count: 700,
          spend_usd: 700,
          total_tokens: 700_000,
          prompt_tokens: 630_000,
          completion_tokens: 70_000,
          cache_hit_count: 70,
          failure_count: 70,
          start_time: "2031-05-01T08:00:00Z",
          end_time: "2031-05-02T08:00:00Z",
          models: ["deepseek-flash", "deepseek-pro"],
          providers: ["deepseek", "openai"],
        },
      }),
    );
    const model = transport([
      completion([call("get_session_cost_summary", { ...dates, user_id: "user-1", session_id: "session-1" })]),
      completion(),
    ]);

    await runLiteAdmin(options(), model.client);

    const url = new URL(String(managementFetch.mock.calls[0][0]));
    const query = url.searchParams;
    expect(url.pathname).toBe("/root/spend/logs/session/ui");
    expect(query.get("session_id")).toBe("session-1");
    expect(query.get("user_id")).toBe("user-1");
    expect(query.get("start_date")).toBe(dates.start_date);
    expect(query.get("end_date")).toBe(dates.end_date);
    expect(query.has("group_by_session")).toBe(false);
    expect(query.get("page_size")).toBe("100");
    expect(query.get("include_summary")).toBe("true");
    expect(managementFetch).toHaveBeenCalledTimes(5);
    expect(new URL(String(managementFetch.mock.calls[1][0])).searchParams.has("include_summary")).toBe(false);
    const result = JSON.parse(String(model.requests[1].messages.at(-1)?.content));
    expect(result.result).toMatchObject({
      found: true,
      session_id: "session-1",
      request_count: 700,
      requests_scanned: 2,
      results_truncated: true,
      metrics_complete: true,
      spend_usd: 700,
      failure_count: 70,
      models: ["deepseek-flash", "deepseek-pro"],
      providers: ["deepseek", "openai"],
      timeline_sample: [{ request_id: "request-1" }, { request_id: "request-2" }],
    });
  });

  it.each([
    [null, "top_sessions", []],
    ["session-empty", "found", false],
  ] as const)("should return an empty session result for session_id=%s", async (sessionId, field, expected) => {
    managementFetch.mockImplementation(async () =>
      json({
        data: [],
        total: 0,
        page: 1,
        page_size: sessionId ? 100 : 200,
        total_pages: 0,
      }),
    );
    const model = transport([
      completion([call("get_session_cost_summary", { ...dates, user_id: "user-1", session_id: sessionId })]),
      completion(),
    ]);

    await runLiteAdmin(options(), model.client);

    const result = JSON.parse(String(model.requests[1].messages.at(-1)?.content));
    expect(result).toMatchObject({ operation: "get_session_cost_summary", success: true });
    expect(result.result[field]).toEqual(expected);
  });

  it("should explain user workload from stored user messages without returning other message roles", async () => {
    const portfolio = {
      data: [
        analysisLog("session-representative", {
          session_id: "session-1",
          spend: 50,
          session_total_spend: 50,
          session_total_count: 120,
          session_total_prompt_tokens: 3_600_000,
          session_models: ["deepseek-flash"],
        }),
      ],
      total: 1,
      page: 1,
      page_size: 200,
      total_pages: 1,
    };
    const requestPage = {
      data: [
        analysisLog("request-early", { spend: 3, startTime: "2031-05-01T08:00:00Z" }),
        analysisLog("request-high", { spend: 12, startTime: "2031-05-01T09:00:00Z" }),
        analysisLog("request-latest", { spend: 2, startTime: "2031-05-01T10:00:00Z" }),
      ],
      total: 120,
      page: 1,
      page_size: 100,
      total_pages: 2,
    };
    managementFetch.mockImplementation(async (input) => {
      const url = new URL(String(input));
      if (url.pathname.endsWith("/spend/logs/ui/request-early")) {
        return json({
          messages: [
            {
              role: "user",
              content: `请分析现有订单代码\n${"x".repeat(1_000)}\n保留结尾验收要求`,
            },
            { role: "assistant", content: "assistant secret" },
          ],
          response: "response secret",
        });
      }
      if (url.pathname.endsWith("/spend/logs/ui/request-high")) {
        return json({
          messages: [
            { role: "system", content: "system secret" },
            { role: "user", content: "请重构订单模块并补充测试" },
            { role: "tool", content: "tool secret" },
          ],
        });
      }
      if (url.pathname.endsWith("/spend/logs/ui/request-latest")) {
        return json({
          messages: "[]",
          proxy_server_request: JSON.stringify({
            input: [
              {
                role: "user",
                content: [{ type: "input_text", text: "请对比费用与工作内容" }],
              },
            ],
          }),
        });
      }
      if (url.pathname.endsWith("/spend/logs/ui")) {
        return json(url.searchParams.get("group_by_session") === "true" ? portfolio : requestPage);
      }
      throw new Error(`Unexpected request: ${url}`);
    });
    const model = transport([
      completion([
        call("analyze_user_workload", {
          ...dates,
          user_id: "user-1",
          session_id: null,
          business_scope: "仅用于订单模块开发",
        }),
      ]),
      completion(),
    ]);

    await runLiteAdmin(options(), model.client);

    expect(managementFetch).toHaveBeenCalledTimes(5);
    const urls = managementFetch.mock.calls.map(([input]) => new URL(String(input)));
    const requestScan = urls.find(({ searchParams }) => searchParams.get("search") === "session-1");
    expect(requestScan?.pathname).toBe("/root/spend/logs/ui");
    expect(requestScan?.searchParams.has("session_id")).toBe(false);
    expect(requestScan?.searchParams.get("sort_by")).toBe("spend");
    expect(requestScan?.searchParams.get("page_size")).toBe("100");
    expect(urls.map(({ pathname }) => pathname)).toEqual(
      expect.arrayContaining([
        "/root/spend/logs/ui/request-early",
        "/root/spend/logs/ui/request-high",
        "/root/spend/logs/ui/request-latest",
      ]),
    );
    const detailCall = managementFetch.mock.calls.find(([input]) =>
      new URL(String(input)).pathname.endsWith("/spend/logs/ui/request-high"),
    );
    expect(detailCall).toBeDefined();
    const detailUrl = new URL(String(detailCall?.[0]));
    expect(detailUrl.searchParams.get("start_date")).toBe("2031-05-01 00:00:00");
    expect(detailUrl.searchParams.get("end_date")).toBe("2031-05-01 23:59:59");
    expect(new Headers(detailCall?.[1]?.headers).get("Authorization")).toBe("Bearer test-session");

    const payload = JSON.parse(String(model.requests[1].messages.at(-1)?.content));
    expect(payload).toMatchObject({
      operation: "analyze_user_workload",
      success: true,
      result: {
        user_id: "user-1",
        requested_session_id: null,
        requested_session_found: null,
        business_scope: "仅用于订单模块开发",
        scope_provided: true,
        sampling: {
          sessions_sampled: 1,
          requests_sampled: 3,
          requests_with_user_messages: 3,
          request_scan_truncated_sessions: 1,
        },
        sessions: [
          {
            session_id: "session-1",
            candidate_requests_scanned: 3,
            candidate_requests_truncated: true,
          },
        ],
      },
    });
    const samples = Object.fromEntries(
      payload.result.sessions[0].request_samples.map((sample: { request_id: string }) => [sample.request_id, sample]),
    ) as Record<string, { user_messages: { text: string; truncated: boolean }[]; content_status: string }>;
    expect(samples["request-early"]).toMatchObject({
      content_status: "recorded",
      user_messages: [{ truncated: true }],
    });
    expect(samples["request-early"].user_messages[0].text).toContain("...[truncated]...");
    expect(samples["request-high"].user_messages[0].text).toBe("请重构订单模块并补充测试");
    expect(samples["request-latest"].user_messages[0].text).toBe("请对比费用与工作内容");
    const serialized = JSON.stringify(payload);
    expect(serialized).not.toContain("system secret");
    expect(serialized).not.toContain("assistant secret");
    expect(serialized).not.toContain("tool secret");
    expect(serialized).not.toContain("response secret");
  });

  it("should keep workload metadata when a sampled request detail cannot be loaded", async () => {
    managementFetch.mockImplementation(async (input) => {
      const url = new URL(String(input));
      if (url.pathname.endsWith("/spend/logs/ui/request-1")) return json({ error: "details unavailable" }, 503);
      if (url.pathname.endsWith("/spend/logs/ui")) {
        if (url.searchParams.get("group_by_session") === "true") {
          return json({
            data: [analysisLog("group", { session_id: "session-1", spend: 8, session_total_spend: 8 })],
            total: 1,
            page: 1,
            page_size: 200,
            total_pages: 1,
          });
        }
        return json({
          data: [analysisLog("request-1", { session_id: "session-1", spend: 8 })],
          total: 1,
          page: 1,
          page_size: 100,
          total_pages: 1,
        });
      }
      throw new Error(`Unexpected request: ${url}`);
    });
    const model = transport([
      completion([
        call("analyze_user_workload", {
          ...dates,
          user_id: "user-1",
          session_id: null,
          business_scope: null,
        }),
      ]),
      completion(),
    ]);

    await runLiteAdmin(options(), model.client);

    const payload = JSON.parse(String(model.requests[1].messages.at(-1)?.content));
    expect(payload).toMatchObject({
      operation: "analyze_user_workload",
      success: true,
      result: {
        scope_provided: false,
        sampling: { requests_sampled: 1, request_details_unavailable: 1 },
        sessions: [
          {
            session_id: "session-1",
            request_samples: [{ request_id: "request-1", content_status: "unavailable" }],
          },
        ],
      },
    });
  });

  it("should return an empty workload result for a missing exact session without scanning requests", async () => {
    managementFetch.mockImplementation(async (input) => {
      const url = new URL(String(input));
      if (url.pathname.endsWith("/spend/logs/session/ui")) {
        return json({
          data: [],
          total: 0,
          page: 1,
          page_size: 100,
          total_pages: 0,
          summary: {
            request_count: 0,
            spend_usd: 0,
            total_tokens: 0,
            prompt_tokens: 0,
            completion_tokens: 0,
            cache_hit_count: 0,
            failure_count: 0,
            start_time: null,
            end_time: null,
            models: [],
            providers: [],
          },
        });
      }
      throw new Error(`Unexpected request: ${url}`);
    });
    const model = transport([
      completion([
        call("analyze_user_workload", {
          ...dates,
          user_id: "user-1",
          session_id: "missing-session",
          business_scope: null,
        }),
      ]),
      completion(),
    ]);

    await runLiteAdmin(options(), model.client);

    expect(managementFetch).toHaveBeenCalledTimes(1);
    const payload = JSON.parse(String(model.requests[1].messages.at(-1)?.content));
    expect(payload).toMatchObject({
      operation: "analyze_user_workload",
      success: true,
      result: {
        requested_session_id: "missing-session",
        requested_session_found: false,
        sessions: [],
        sampling: {
          sessions_discovered: 0,
          sessions_sampled: 0,
          requests_sampled: 0,
        },
      },
    });
  });
});

describe("usage access", () => {
  it("should query global usage across users, teams and tags without exposing management tools", async () => {
    const input = { ...options(), access: { mode: "usage", scope: { type: "global" } } as const };
    const model = transport([
      completion([
        call("get_usage_data", { ...dates, user_id: null }, "global"),
        call("get_team_usage_data", { ...dates, team_ids: null }, "teams"),
        call("get_tag_usage_data", { ...dates, tags: null }, "tags"),
      ]),
      completion(),
    ]);

    await runLiteAdmin(input, model.client);

    expect(managementFetch.mock.calls.map(([url]) => new URL(String(url)).pathname)).toEqual([
      "/root/user/daily/activity/aggregated",
      "/root/team/daily/activity/aggregated",
      "/root/tag/daily/activity/aggregated",
    ]);
    expect(new URL(String(managementFetch.mock.calls[0][0])).searchParams.has("user_id")).toBe(false);
    expect(input.confirm).not.toHaveBeenCalled();
    expect(input.onMessage).toHaveBeenCalledExactlyOnceWith("Done");
    expect(model.requests[0].tools?.map((tool) => (tool.type === "function" ? tool.function.name : null))).toEqual([
      "render_usage_chart",
      "get_usage_data",
      "get_monthly_usage_comparison",
      "get_team_usage_data",
      "get_tag_usage_data",
    ]);
  });

  it("should fetch a server-aggregated monthly comparison in one tool call", async () => {
    managementFetch.mockImplementation(async () => json(monthlyComparison()));
    const input = options();
    const args = { start_date: "2026-01-01", end_date: "2026-03-31", user_id: null };
    const model = transport([
      completion([call("get_monthly_usage_comparison", args)]),
      (request) =>
        completion([
          call(
            "render_usage_chart",
            { source_id: chartSourceId(request), view: "monthly_spend" },
            "call-monthly-chart",
          ),
        ]),
      completion([], "Monthly comparison ready."),
    ]);

    await runLiteAdmin(input, model.client);

    expect(managementFetch).toHaveBeenCalledTimes(1);
    const url = new URL(String(managementFetch.mock.calls[0][0]));
    expect(url.pathname).toBe("/root/aria/usage/monthly-comparison");
    expect(url.searchParams.get("start_date")).toBe("2026-01-01");
    expect(url.searchParams.get("end_date")).toBe("2026-03-31");
    expect(url.searchParams.has("user_id")).toBe(false);
    expect(model.requests[1].messages.at(-1)).toMatchObject({
      role: "tool",
      content: expect.stringContaining('"month_count":3'),
    });
    expect(model.requests[1].messages.at(-1)?.content).toContain('"model":"alpha"');
    expect(input.onChart).toHaveBeenCalledWith(
      expect.objectContaining({
        title: "Monthly spend",
        data: [{ label: "2026-01", value: 15 }],
      }),
    );
    expect(input.onMessage).toHaveBeenCalledExactlyOnceWith("Monthly comparison ready.");
  });

  it("should bind monthly comparison to the signed-in user's identity", async () => {
    managementFetch.mockImplementation(async () => json(monthlyComparison("user", "signed-in-user")));
    const input = {
      ...options(),
      access: { mode: "usage", scope: { type: "user", userId: "signed-in-user" } } as const,
    };
    const model = transport([
      completion([call("get_monthly_usage_comparison", { start_date: "2026-01-01", end_date: "2026-03-31" })]),
      completion(),
    ]);

    await runLiteAdmin(input, model.client);

    const url = new URL(String(managementFetch.mock.calls[0][0]));
    expect(url.pathname).toBe("/root/aria/usage/monthly-comparison");
    expect(url.searchParams.get("user_id")).toBe("signed-in-user");
    expect(input.onMessage).toHaveBeenCalledExactlyOnceWith("Done");
  });

  it("should reject a monthly comparison wider than 36 calendar months before calling the gateway", async () => {
    const input = options();
    const model = transport([
      completion([
        call("get_monthly_usage_comparison", {
          start_date: "2024-01-01",
          end_date: "2027-01-01",
          user_id: null,
        }),
      ]),
      completion(),
    ]);

    await runLiteAdmin(input, model.client);

    expect(managementFetch).not.toHaveBeenCalled();
    expect(model.requests).toHaveLength(2);
    expect(input.onMessage).toHaveBeenCalledExactlyOnceWith("Done");
  });

  it.each([
    ["keys_list", { ...pages, team_id: null, user_id: null }],
    ["team_info", { team_id: "team-1" }],
    ["budget_info", { budgets: ["budget-1"] }],
    ["key_create", keyFields],
  ])("should reject management operation %s for a usage-only session", async (name, args) => {
    const input = { ...options(), access: { mode: "usage", scope: { type: "global" } } as const };
    const model = transport([completion([call(String(name), args)]), completion()]);

    await runLiteAdmin(input, model.client);

    expect(managementFetch).not.toHaveBeenCalled();
    expect(input.confirm).not.toHaveBeenCalled();
    expect(input.onResult).not.toHaveBeenCalled();
  });

  it("should bind a user's usage lookup to their signed-in identity", async () => {
    const input = {
      ...options(),
      access: { mode: "usage", scope: { type: "user", userId: "signed-in-user" } } as const,
    };
    const model = transport([completion([call("get_usage_data", dates)]), completion()]);

    await runLiteAdmin(input, model.client);

    expect(managementFetch).toHaveBeenCalledTimes(1);
    const query = new URL(String(managementFetch.mock.calls[0][0])).searchParams;
    expect(query.get("user_id")).toBe("signed-in-user");
    expect(query.get("start_date")).toBe(dates.start_date);
    expect(query.get("end_date")).toBe(dates.end_date);
    expect(query.get("api_key_limit")).toBe("20");
    expect(input.confirm).not.toHaveBeenCalled();
    expect(input.onMessage).toHaveBeenCalledExactlyOnceWith("Done");
  });

  it.each([
    ["get_usage_data", { ...dates, user_id: "other-user" }],
    ["get_monthly_usage_comparison", { start_date: "2026-01-01", end_date: "2026-03-31", user_id: "other-user" }],
    ["get_team_usage_data", { ...dates, team_ids: null }],
    ["get_tag_usage_data", { ...dates, tags: null }],
  ])("should reject usage outside the signed-in user's scope through %s", async (name, args) => {
    const input = {
      ...options(),
      access: { mode: "usage", scope: { type: "user", userId: "signed-in-user" } } as const,
    };
    const model = transport([completion([call(String(name), args)]), completion()]);

    await runLiteAdmin(input, model.client);

    expect(managementFetch).not.toHaveBeenCalled();
    expect(input.confirm).not.toHaveBeenCalled();
  });

  it("should refuse user usage when the session has no user identity", async () => {
    const input = { ...options(), access: { mode: "usage", scope: { type: "user", userId: "" } } as const };
    const model = transport([completion([call("get_usage_data", dates)]), completion()]);

    await runLiteAdmin(input, model.client);

    expect(managementFetch).not.toHaveBeenCalled();
    expect(model.requests[1].messages.at(-1)).toMatchObject({
      role: "tool",
      content: JSON.stringify({
        operation: "get_usage_data",
        success: false,
        message: "The gateway could not complete this lookup.",
      }),
    });
  });
});

describe("usage charts", () => {
  it.each(["global", "user"] as const)(
    "should derive a %s chart from the fetched usage source and then return the answer",
    async (scope) => {
      const access =
        scope === "global"
          ? ({ mode: "usage", scope: { type: "global" } } as const)
          : ({ mode: "usage", scope: { type: "user", userId: "signed-in-user" } } as const);
      const input = { ...options(), access };
      managementFetch.mockImplementation(async () =>
        json({
          results: [
            {
              date: dates.start_date,
              metrics: { spend: 15, api_requests: 30, total_tokens: 800 },
              breakdown: {
                models: {
                  "smaller-model": { metrics: { spend: 5, api_requests: 10, total_tokens: 200 } },
                  "larger-model": { metrics: { spend: 10, api_requests: 20, total_tokens: 600 } },
                },
              },
            },
          ],
          metadata: { total_spend: 15 },
        }),
      );
      const args = scope === "global" ? { ...dates, user_id: null } : dates;
      const model = transport([
        completion([call("get_usage_data", args)]),
        (request) =>
          completion([call("render_usage_chart", { source_id: chartSourceId(request), view: "model_spend" })]),
        completion([], "The larger model accounts for two thirds of spend."),
      ]);

      await runLiteAdmin(input, model.client);

      const expectedChart = {
        kind: "bar",
        title: "Spend by model",
        period: `${dates.start_date} to ${dates.end_date} (UTC)`,
        scope: scope === "global" ? "Gateway usage" : "Your usage",
        unit: "usd",
        total: 15,
        data: [
          { label: "larger-model", value: 10 },
          { label: "smaller-model", value: 5 },
        ],
        note: undefined,
      };
      expect(input.onChart).toHaveBeenCalledExactlyOnceWith(expectedChart);
      expect(input.onMessage).toHaveBeenCalledExactlyOnceWith("The larger model accounts for two thirds of spend.");
      expect(managementFetch).toHaveBeenCalledTimes(1);
      expect(input.confirm).not.toHaveBeenCalled();
      const query = new URL(String(managementFetch.mock.calls[0][0])).searchParams;
      expect(query.get("user_id")).toBe(scope === "user" ? "signed-in-user" : null);
      expect(JSON.parse(String(model.requests[2].messages.at(-1)?.content))).toMatchObject({
        success: true,
        chart: { total: 15 },
      });
    },
  );

  it("should reject an unknown source without fetching data or showing a chart", async () => {
    const input = options();
    const model = transport([
      completion([call("render_usage_chart", { source_id: "not-fetched", view: "daily_spend" })]),
      completion([], "I need to look up usage first."),
    ]);

    await runLiteAdmin(input, model.client);

    expect(input.onChart).not.toHaveBeenCalled();
    expect(managementFetch).not.toHaveBeenCalled();
    expect(JSON.parse(String(model.requests[1].messages.at(-1)?.content))).toMatchObject({ success: false });
    expect(input.onMessage).toHaveBeenCalledExactlyOnceWith("I need to look up usage first.");
  });

  it("should reject a source from a previous turn even when the session is unchanged", async () => {
    managementFetch.mockImplementation(async () =>
      json({ results: [{ date: dates.start_date, metrics: { spend: 8, api_requests: 2, total_tokens: 100 } }] }),
    );
    const input = options();
    const first = transport([completion([call("get_usage_data", { ...dates, user_id: null })]), completion()]);
    await runLiteAdmin(input, first.client);
    const earlierSource = chartSourceId(first.requests[1]);
    const next = transport([
      completion([call("render_usage_chart", { source_id: earlierSource, view: "daily_spend" })]),
      completion(),
    ]);

    await runLiteAdmin(input, next.client);

    expect(input.onChart).not.toHaveBeenCalled();
    expect(managementFetch).toHaveBeenCalledTimes(1);
    expect(JSON.parse(String(next.requests[1].messages.at(-1)?.content))).toMatchObject({ success: false });
  });

  it("should explain an empty lookup without rendering a fabricated chart", async () => {
    managementFetch.mockImplementation(async () => json({ results: [] }));
    const input = options();
    const model = transport([
      completion([call("get_usage_data", { ...dates, user_id: null })]),
      (request) => completion([call("render_usage_chart", { source_id: chartSourceId(request), view: "daily_spend" })]),
      completion([], "There is no recorded usage for this period."),
    ]);

    await runLiteAdmin(input, model.client);

    expect(input.onChart).not.toHaveBeenCalled();
    expect(JSON.parse(String(model.requests[2].messages.at(-1)?.content))).toMatchObject({ success: false });
    expect(input.onMessage).toHaveBeenCalledExactlyOnceWith("There is no recorded usage for this period.");
  });
});

describe("SDK conversation and action lifecycle", () => {
  it("emits new assistant text before its action review without replaying input history", async () => {
    const events = vi.fn<(event: string) => void>();
    const input = options();
    input.onMessage.mockImplementation((text) => events(`assistant:${text}`));
    input.confirm.mockImplementation(async () => {
      events("review");
      return true;
    });
    input.onResult.mockImplementation(() => events("completed"));
    const model = transport([completion([call("key_create", keyFields)], "I'll create that key."), completion()]);
    await runLiteAdmin(
      { ...input, messages: [{ role: "assistant", content: "Old answer" }, ...input.messages] },
      model.client,
    );
    expect(events.mock.calls.flat()).toEqual([
      "assistant:I'll create that key.",
      "review",
      "completed",
      "assistant:Done",
    ]);
  });

  it("waits for approval and delivers a generated key only in the action result", async () => {
    const approval = deferred<boolean>();
    const reviewed = deferred<void>();
    const input = options();
    input.confirm.mockImplementation(async () => {
      reviewed.resolve();
      return approval.promise;
    });
    managementFetch.mockImplementation(async () =>
      json({ key: "sk-private-new-key", key_alias: "New key", metadata: { secret: "hidden" } }),
    );
    const model = transport([completion([call("key_create", keyFields)]), completion()]);
    const running = runLiteAdmin(input, model.client);
    await reviewed.promise;
    expect(managementFetch).not.toHaveBeenCalled();
    approval.resolve(true);
    await running;
    expect(input.onResult).toHaveBeenCalledExactlyOnceWith(input.confirm.mock.calls[0][0], {
      status: "completed",
      key: "sk-private-new-key",
    });
    expect(JSON.stringify(model.requests)).not.toContain("sk-private-new-key");
    expect(JSON.stringify(model.requests)).not.toContain("hidden");
  });

  it("cancels a review without dispatch or an action result", async () => {
    const input = options();
    input.confirm.mockResolvedValue(false);
    const model = transport([completion([call("key_create", keyFields)])]);
    await expect(runLiteAdmin(input, model.client)).rejects.toThrow("Action cancelled");
    expect(managementFetch).not.toHaveBeenCalled();
    expect(input.onResult).not.toHaveBeenCalled();
    expect(model.requests).toHaveLength(1);
  });

  it("aborts a pending review without dispatch even if it later resolves as approved", async () => {
    const controller = new AbortController();
    const approval = deferred<boolean>();
    const reviewed = deferred<void>();
    const input = { ...options(), signal: controller.signal };
    input.confirm.mockImplementation(async () => {
      reviewed.resolve();
      return approval.promise;
    });
    const model = transport([completion([call("key_create", keyFields)])]);
    const running = runLiteAdmin(input, model.client);
    const rejected = expect(running).rejects.toBeInstanceOf(Error);
    await reviewed.promise;
    controller.abort();
    approval.resolve(true);
    await rejected;
    expect(managementFetch).not.toHaveBeenCalled();
    expect(input.onResult).not.toHaveBeenCalled();
  });

  it("checks the current session again after approval", async () => {
    const input = options();
    input.confirm.mockImplementation(async () => {
      input.assertCurrent.mockImplementation(() => {
        throw new Error("Session changed");
      });
      return true;
    });
    const model = transport([completion([call("key_create", keyFields)])]);
    await expect(runLiteAdmin(input, model.client)).rejects.toThrow("Session changed");
    expect(managementFetch).not.toHaveBeenCalled();
    expect(input.onResult).not.toHaveBeenCalled();
  });

  it.each([200, 500])("does not publish an old session's write response (HTTP %s)", async (status) => {
    const input = options();
    managementFetch.mockImplementation(async () => {
      input.assertCurrent.mockImplementation(() => {
        throw new Error("Session changed");
      });
      return json({ key: "sk-old-session" }, status);
    });
    const model = transport([completion([call("key_create", keyFields)])]);
    await expect(runLiteAdmin(input, model.client)).rejects.toThrow("Session changed");
    expect(input.onResult).not.toHaveBeenCalled();
    expect(input.onMessage).not.toHaveBeenCalled();
    expect(model.requests).toHaveLength(1);
  });

  it("reports an uncertain write once and stops without retrying or sending its error to the model", async () => {
    managementFetch.mockImplementation(async () => json({ error: { message: "secret from provider" } }, 500));
    const input = options();
    const model = transport([completion([call("key_create", keyFields)])]);
    await expect(runLiteAdmin(input, model.client)).rejects.toThrow("could not be verified");
    expect(managementFetch).toHaveBeenCalledTimes(1);
    expect(input.onResult).toHaveBeenCalledExactlyOnceWith(input.confirm.mock.calls[0][0], {
      status: "unknown",
      message: "The change could not be verified. Check the resource before trying again.",
    });
    expect(model.requests).toHaveLength(1);
    expect(JSON.stringify(input.onResult.mock.calls)).not.toContain("secret from provider");
  });

  it("retains a completed write when the following model request fails", async () => {
    const input = options();
    const model = transport([completion([call("key_create", keyFields)]), completion()], [200, 500]);
    await expect(runLiteAdmin(input, model.client)).rejects.toBeInstanceOf(Error);
    expect(input.onResult).toHaveBeenCalledExactlyOnceWith(input.confirm.mock.calls[0][0], { status: "completed" });
    expect(managementFetch).toHaveBeenCalledTimes(1);
    expect(model.requests).toHaveLength(2);
  });

  it("returns only a bounded failure description for a failed lookup", async () => {
    managementFetch.mockImplementation(async () => json({ detail: "private failure" }, 403));
    const model = transport([completion([call("teams_list", teamsArgs)]), completion()]);
    await runLiteAdmin(options(), model.client);
    const failure = {
      operation: "teams_list",
      success: false,
      status: 403,
      message: "The gateway could not complete this lookup.",
    };
    expect(model.requests[1].messages.at(-1)).toMatchObject({
      role: "tool",
      content: JSON.stringify(failure),
    });
    expect(JSON.stringify(model.requests)).not.toContain("private failure");
  });

  it("limits history, omits action messages and uses the current date", async () => {
    vi.useFakeTimers({ toFake: ["Date"] });
    vi.setSystemTime(new Date("2031-05-01T00:00:00Z"));
    const model = transport([completion()]);
    const messages: LiteAdminOptions["messages"] = [
      ...Array.from({ length: 30 }, (_, index) => ({ role: "user" as const, content: String(index) })),
      { role: "tool", content: "private action result" },
    ];
    await runLiteAdmin({ ...options(), messages }, model.client);
    expect(model.requests[0].messages).toHaveLength(21);
    expect(model.requests[0].messages[0]).toMatchObject({
      role: "system",
      content: expect.stringContaining(new Date().toISOString().slice(0, 10)),
    });
    expect(model.requests[0].messages[1]).toEqual({ role: "user", content: "10" });
    expect(JSON.stringify(model.requests)).not.toContain("private action result");
  });

  it("rejects oversized messages before requesting inference", async () => {
    const model = transport([completion()]);
    await expect(
      runLiteAdmin(
        { ...options(), messages: [{ role: "user", content: "x".repeat(MAX_INPUT_LENGTH + 1) }] },
        model.client,
      ),
    ).rejects.toThrow("8,000");
    expect(model.fetchImpl).not.toHaveBeenCalled();
  });

  it("truncates a long prior assistant response while still accepting the next user request", async () => {
    const model = transport([completion()]);
    const input = options();
    await runLiteAdmin(
      { ...input, messages: [{ role: "assistant", content: "a".repeat(MAX_INPUT_LENGTH + 500) }, ...input.messages] },
      model.client,
    );
    expect(model.requests[0].messages[1]).toEqual({ role: "assistant", content: "a".repeat(MAX_INPUT_LENGTH) });
    expect(input.onMessage).toHaveBeenCalledExactlyOnceWith("Done");
  });

  it("allows 32 sequential tool actions and a final answer", async () => {
    const toolRounds = 32;
    const model = transport([
      ...Array.from({ length: toolRounds }, (_, index) =>
        completion([call("teams_list", teamsArgs, `round-${index}`)]),
      ),
      completion(),
    ]);
    const input = options();
    await runLiteAdmin(input, model.client);
    expect(model.requests).toHaveLength(33);
    expect(managementFetch).toHaveBeenCalledTimes(toolRounds);
    expect(input.onMessage).toHaveBeenCalledExactlyOnceWith("Done");
  });

  it("allows 32 tool actions in one completion and a final answer", async () => {
    const model = transport([
      completion(Array.from({ length: 32 }, (_, index) => call("teams_list", teamsArgs, String(index)))),
      completion(),
    ]);
    const input = options();
    await runLiteAdmin(input, model.client);
    expect(managementFetch).toHaveBeenCalledTimes(32);
    expect(input.onMessage).toHaveBeenCalledExactlyOnceWith("Done");
  });

  it("blocks the 33rd tool action", async () => {
    const model = transport([
      completion(Array.from({ length: 33 }, (_, index) => call("teams_list", teamsArgs, String(index)))),
    ]);
    await expect(runLiteAdmin(options(), model.client)).rejects.toThrow("action limit");
    expect(managementFetch).toHaveBeenCalledTimes(32);
    expect(model.requests).toHaveLength(1);
  });

  it.each([200, 503])(
    "counts prior results across rounds before reviewing an over-budget action (HTTP %s)",
    async (status) => {
      managementFetch.mockImplementation(async () => json({}, status));
      const input = options();
      const rounds = 8;
      const model = transport([
        ...Array.from({ length: rounds }, (_, round) =>
          completion(
            Array.from({ length: Math.min(4, 32 - round * 4) }, (_, index) =>
              call("teams_list", teamsArgs, `${round}-${index}`),
            ),
          ),
        ),
        completion([call("key_create", keyFields)]),
      ]);
      await expect(runLiteAdmin(input, model.client)).rejects.toThrow("action limit");
      expect(managementFetch).toHaveBeenCalledTimes(32);
      expect(input.confirm).not.toHaveBeenCalled();
      expect(model.requests).toHaveLength(rounds + 1);
    },
  );

  it("counts SDK-rejected calls toward the action budget", async () => {
    const input = options();
    const model = transport([
      completion([
        ...Array.from({ length: 32 }, (_, index) => call("unknown_tool", {}, String(index))),
        call("key_create", keyFields, "valid"),
      ]),
    ]);
    await expect(runLiteAdmin(input, model.client)).rejects.toThrow("action limit");
    expect(managementFetch).not.toHaveBeenCalled();
    expect(input.confirm).not.toHaveBeenCalled();
  });

  it("does not retry failed model requests", async () => {
    const model = transport([completion()], 500);
    await expect(runLiteAdmin(options(), model.client)).rejects.toBeInstanceOf(Error);
    expect(model.fetchImpl).toHaveBeenCalledTimes(1);
  });

  it.each(["Authorization", "x-admin-session"])(
    "rejects inference redirects and uses %s in the production client",
    async (header) => {
      registerAuthHeaderNameGetter(() => header);
      const model = transport([completion()]);
      vi.stubGlobal("fetch", model.fetchImpl);
      await runLiteAdmin(options());
      const [url, init] = model.fetchImpl.mock.calls[0];
      expect(url).toBe("https://inference.example/chat/completions");
      expect(init?.redirect).toBe("error");
      expect(new Headers(init?.headers).get(header)).toBe("Bearer test-session");
      if (header !== "Authorization") expect(new Headers(init?.headers).has("Authorization")).toBe(false);
    },
  );
});

describe("inference destination", () => {
  const destinations = [
    ["", "/gateway", "https://dashboard.example/ui/", "https://dashboard.example/gateway", false],
    ["v1", "/gateway", "https://dashboard.example/ui/", "https://dashboard.example/v1", false],
    [
      "https://DASHBOARD.example:443/gateway",
      "/gateway",
      "https://dashboard.example/ui/",
      "https://dashboard.example/gateway",
      false,
    ],
    ["https://models.example/v1", "/gateway", "https://dashboard.example/ui/", "https://models.example/v1", true],
    ["//models.example/v1", "/gateway", "https://dashboard.example/ui/", "https://models.example/v1", true],
    ["", "https://management.example/root", "https://dashboard.example/ui/", "https://management.example/root", false],
    ["http://localhost:4001", "http://localhost:4000", "http://localhost:3000/ui", "http://localhost:4001/", true],
  ] as const;
  const destinationCases = destinations.map(([candidate, management, page, baseUrl, requiresConsent]) => ({
    candidate,
    management,
    page,
    baseUrl,
    requiresConsent,
  }));
  it.each(destinationCases)(
    "resolves $candidate and requires consent only for a distinct management origin",
    ({ candidate, management, page, baseUrl, requiresConsent }) => {
      expect(resolveInferenceTarget(candidate, management, page)).toEqual({ baseUrl, requiresConsent, error: null });
    },
  );

  it.each([
    "https://",
    "javascript:alert(1)",
    "https://user:secret@models.example",
    "https://models.example?secret",
    "https://models.example#secret",
    "https://models.example?",
    "https://models.example#",
    "http://models.example",
  ])("rejects unsafe inference configuration without echoing secrets", (candidate) => {
    const result = resolveInferenceTarget(candidate, "https://management.example", "https://dashboard.example/ui/");
    expect(result).toMatchObject({ baseUrl: null, requiresConsent: false, error: expect.any(String) });
    expect(result.error).not.toContain("secret");
  });

  it("rejects an HTTPS management downgrade even on an HTTP development page", () => {
    expect(
      resolveInferenceTarget("http://models.example", "https://management.example", "http://localhost/ui").baseUrl,
    ).toBeNull();
  });
});

describe("preferred LiteAdmin model", () => {
  it("prefers the Anthropic provider over provider names inside other routes", () => {
    const fallback = { model_group: "bedrock/anthropic.claude-sonnet-5-5", providers: ["bedrock"] };
    const direct = { model_group: "claude-sonnet-5-5", providers: ["anthropic"] };
    expect(getPreferredLiteAdminModel([fallback, direct])).toBe(direct.model_group);
    expect(getPreferredLiteAdminModel([fallback])).toBe(fallback.model_group);
  });

  it.each([
    "sonnet-5-5",
    "anthropic/claude-sonnet-5-5",
    "bedrock/us.anthropic.claude-sonnet-5-5-v1:0",
    "openrouter/anthropic/claude-sonnet-5.5",
    "vertex_ai/claude-sonnet-5-5@default",
    "azure_ai/claude-sonnet-5-5",
  ])("uses an available Sonnet 5.5 route named %s", (model_group) => {
    expect(getPreferredLiteAdminModel([{ model_group }])).toBe(model_group);
  });

  it("should choose the first available chat model when the preferred route is unavailable", () => {
    const fallback = { model_group: "chat-alias", mode: "chat" };
    expect(
      getPreferredLiteAdminModel([
        { model_group: "embedding-model", mode: "embedding" },
        fallback,
        { model_group: "another-chat-model", mode: "chat" },
      ]),
    ).toBe(fallback.model_group);
    expect(getPreferredLiteAdminModel([{ model_group: "unspecified-mode" }])).toBe("unspecified-mode");
  });

  it("should leave the choice empty only when no chat models are available", () => {
    expect(getPreferredLiteAdminModel([])).toBeNull();
    expect(
      getPreferredLiteAdminModel([
        { model_group: "embedding-model", mode: "embedding" },
        { model_group: "image-model", mode: "image_generation" },
      ]),
    ).toBeNull();
  });
});
