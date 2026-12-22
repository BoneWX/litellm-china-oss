import { describe, expect, it } from "vitest";
import {
  analyzeUserWorkload,
  extractUserMessageExcerpts,
  selectWorkloadRequests,
  uniqueWorkloadSessions,
  workloadDetailWindow,
  WORKLOAD_EXCERPT_CHARACTERS,
  type WorkloadSessionSummary,
} from "./workloadAnalysis";

const log = (requestId: string, overrides: Record<string, unknown> = {}) => ({
  request_id: requestId,
  model: "deepseek-flash",
  model_id: "model-id",
  custom_llm_provider: "deepseek",
  user: "user-1",
  session_id: "session-1",
  call_type: "chat",
  status: "success",
  spend: 1,
  total_tokens: 1_000,
  prompt_tokens: 900,
  completion_tokens: 100,
  startTime: "2031-05-01T08:00:00Z",
  endTime: "2031-05-01T08:00:01Z",
  request_duration_ms: 1_000,
  ttft_ms: 100,
  cache_hit: false,
  ...overrides,
});

const logPage = (
  data: readonly Record<string, unknown>[],
  metadata: { total?: number; total_pages?: number } = {},
) => ({
  data,
  total: metadata.total ?? data.length,
  page: 1,
  page_size: 100,
  total_pages: metadata.total_pages ?? 1,
});

const session: WorkloadSessionSummary = {
  session_id: "session-1",
  spend_usd: 20,
  request_count: 4,
  average_prompt_tokens: 30_000,
  models: ["deepseek-flash"],
};
const period = { start_date: "2031-05-01", end_date: "2031-05-02" };

describe("Aria workload analysis", () => {
  it("selects the highest-spend request plus earliest and latest sampled requests without crossing sessions", () => {
    const selection = selectWorkloadRequests(
      logPage(
        [
          log("request-1", { spend: 2, startTime: "2031-05-01T08:00:00Z" }),
          log("request-2", { spend: 12, startTime: "2031-05-01T09:00:00Z" }),
          log("request-3", { spend: 3, startTime: "2031-05-01T10:00:00Z" }),
          log("request-4", { spend: 1, startTime: "2031-05-01T11:00:00Z" }),
          log("other-session", { session_id: "session-2", spend: 100 }),
          log("session-1", { spend: 100, startTime: "2031-04-30T23:59:59Z" }),
        ],
        { total: 120, total_pages: 2 },
      ),
      "session-1",
      period,
    );

    expect(selection.requests.map(({ request }) => request.request_id)).toEqual([
      "request-1",
      "request-2",
      "request-4",
    ]);
    expect(selection.requests.map(({ reasons }) => reasons)).toEqual([
      ["earliest_sampled"],
      ["highest_spend"],
      ["latest_sampled"],
    ]);
    expect(selection.scanned).toBe(4);
    expect(selection.truncated).toBe(true);
  });

  it("deduplicates request ids and breaks equal-cost ties deterministically", () => {
    const selection = selectWorkloadRequests(
      logPage([
        log("request-b", { spend: 10, startTime: "2031-05-01T08:00:00Z" }),
        log("request-a", { spend: 10, startTime: "2031-05-01T08:00:00Z" }),
        log("request-a", { spend: 10, startTime: "2031-05-01T08:00:00Z" }),
        log("request-later", { spend: 1, startTime: "2031-05-01T09:00:00Z" }),
      ]),
      "session-1",
      period,
    );

    expect(selection.requests.map(({ request }) => request.request_id)).toEqual(["request-a", "request-later"]);
    expect(selection.requests[0].reasons).toEqual(["highest_spend", "earliest_sampled"]);
    expect(selection.scanned).toBe(3);
  });

  it("extracts only the longest and latest user text and truncates large messages in the middle", () => {
    const longRequest = `请重构订单模块\n开头关键信息 ${"a".repeat(1_200)} 结尾验证要求`;
    const result = extractUserMessageExcerpts({
      messages: [
        { role: "system", content: "system secret" },
        { role: "user", content: longRequest },
        { role: "assistant", content: "assistant secret" },
        { role: "user", content: "补充一个中间要求" },
        { role: "tool", content: "tool secret" },
        { role: "user", content: "请继续完成测试并说明费用原因" },
      ],
      response: "response secret",
    });

    expect(result.content_status).toBe("recorded");
    expect(result.user_message_count).toBe(3);
    expect(result.omitted_user_messages).toBe(1);
    expect(result.user_messages.map(({ selection }) => selection)).toEqual(["longest", "latest"]);
    expect(result.user_messages[0]).toMatchObject({
      original_characters: longRequest.length,
      truncated: true,
    });
    expect(result.user_messages[0].text.length).toBeLessThanOrEqual(WORKLOAD_EXCERPT_CHARACTERS);
    expect(result.user_messages[0].text).toContain("请重构订单模块");
    expect(result.user_messages[0].text).toContain("结尾验证要求");
    expect(result.user_messages[1].text).toBe("请继续完成测试并说明费用原因");
    expect(JSON.stringify(result)).not.toContain("secret");
    expect(JSON.stringify(result)).not.toContain("补充一个中间要求");
  });

  it("falls back to stored Responses API input when messages are empty", () => {
    const prompt = "分析这批数据并生成报告";
    const result = extractUserMessageExcerpts({
      messages: "[]",
      proxy_server_request: JSON.stringify({
        model: "deepseek-flash",
        input: [
          {
            role: "user",
            content: [{ type: "input_text", text: prompt }],
          },
          { type: "function_call_output", call_id: "call-1", output: "private tool result" },
        ],
      }),
    });

    expect(result).toEqual({
      content_status: "recorded",
      user_message_count: 1,
      omitted_user_messages: 0,
      user_messages: [
        {
          selection: "only",
          text: prompt,
          original_characters: prompt.length,
          truncated: false,
        },
      ],
    });
  });

  it("prefers user messages, accepts only allowlisted text blocks and ignores missing or unknown roles", () => {
    const result = extractUserMessageExcerpts({
      messages: [
        { content: "missing role is not user" },
        { role: "developer", content: "developer is excluded" },
        { role: "USER", content: "uppercase role is not explicit user" },
        {
          role: "user",
          content: [
            { type: "text", text: "只提取这段文本" },
            { type: "image_url", image_url: { url: "https://private.example/image.png" } },
            { type: "tool_use", name: "private-tool", input: { secret: "tool arguments" } },
            { type: "unknown", payload: "unknown provider object" },
          ],
        },
        { role: "user", content: { private: "unknown content object" } },
      ],
      proxy_server_request: JSON.stringify({ input: "备用输入不应覆盖 messages" }),
    });

    expect(result.content_status).toBe("recorded");
    expect(result.user_message_count).toBe(1);
    expect(result.user_messages[0].text).toBe("只提取这段文本");
    const serialized = JSON.stringify(result);
    for (const excluded of [
      "missing role",
      "developer is excluded",
      "uppercase role",
      "private.example",
      "tool arguments",
      "unknown provider object",
      "unknown content object",
      "备用输入",
    ]) {
      expect(serialized).not.toContain(excluded);
    }
  });

  it("unwraps serialized and body-wrapped request payloads", () => {
    const result = extractUserMessageExcerpts({
      messages: "{}",
      proxy_server_request: JSON.stringify({
        body: {
          messages: [{ role: "user", content: "请检查封装请求中的用户任务" }],
        },
      }),
    });

    expect(result).toMatchObject({
      content_status: "recorded",
      user_messages: [{ text: "请检查封装请求中的用户任务" }],
    });
  });

  it("does not present redacted-only or malformed content as a user prompt", () => {
    expect(
      extractUserMessageExcerpts({
        messages: [{ role: "user", content: "redacted-by-litellm" }],
        proxy_server_request: "{}",
      }).content_status,
    ).toBe("not_recorded");
    expect(extractUserMessageExcerpts("{not-json").content_status).toBe("unavailable");
    const oversized = `{"messages":[{"role":"user","content":"${"x".repeat(4_000_000)}"}]}`;
    expect(extractUserMessageExcerpts(oversized).content_status).toBe("unavailable");
    const oversizedDecoded = { messages: [{ role: "user", content: "x".repeat(4_000_001) }] };
    expect(extractUserMessageExcerpts(oversizedDecoded).content_status).toBe("unavailable");
  });

  it("truncates long emoji text without splitting surrogate pairs", () => {
    const prompt = `${"😀".repeat(1_000)}尾部验收要求`;
    const result = extractUserMessageExcerpts({
      messages: [{ role: "user", content: prompt }],
    });
    const text = result.user_messages[0].text;
    let wellFormed = true;
    for (let index = 0; index < text.length; index += 1) {
      const code = text.charCodeAt(index);
      if (code >= 0xd800 && code <= 0xdbff) {
        const next = text.charCodeAt(index + 1);
        if (next < 0xdc00 || next > 0xdfff) wellFormed = false;
        index += 1;
      } else if (code >= 0xdc00 && code <= 0xdfff) {
        wellFormed = false;
      }
    }

    expect(result.user_messages[0]).toMatchObject({
      original_characters: 1_006,
      truncated: true,
    });
    expect(Array.from(text).length).toBeLessThanOrEqual(WORKLOAD_EXCERPT_CHARACTERS);
    expect(text).toContain("尾部验收要求");
    expect(wellFormed).toBe(true);
  });

  it("builds custom-logger-compatible UTC detail windows", () => {
    expect(workloadDetailWindow("2031-05-01T23:30:00Z")).toEqual({
      start_date: "2031-05-01 00:00:00",
      end_date: "2031-05-01 23:59:59",
    });
    expect(workloadDetailWindow(null)).toBeNull();
    expect(workloadDetailWindow("not-a-date")).toBeNull();
  });

  it.each([
    [null, "unavailable"],
    [{ messages: "{}", proxy_server_request: {} }, "not_recorded"],
    [{ messages: [{ role: "assistant", content: "only an answer" }] }, "no_user_message"],
  ] as const)("distinguishes missing stored content for payload %j", (payload, expected) => {
    expect(extractUserMessageExcerpts(payload).content_status).toBe(expected);
  });

  it("reports sampling coverage and keeps business-scope judgment conditional on caller input", () => {
    const selection = selectWorkloadRequests(
      logPage([log("request-1", { spend: 8, startTime: "2031-05-01T08:00:00Z" })]),
      "session-1",
      period,
    );
    const baseInput = {
      userId: "user-1",
      period,
      requestedSessionId: null,
      portfolio: {
        sessions_scanned: 1,
        total_sessions_reported: 1,
        pages_scanned: 1,
        results_truncated: false,
        top_sessions: [],
      },
      sessionDetail: null,
      evidence: [
        {
          session,
          selection,
          details: [{ request_id: "request-1", payload: null }],
        },
      ],
    };

    const withoutScope = analyzeUserWorkload({ ...baseInput, businessScope: null });
    expect(withoutScope).toMatchObject({
      scope_provided: false,
      business_scope: null,
      sampling: {
        sessions_discovered: 1,
        sessions_sampled: 1,
        requests_sampled: 1,
        requests_with_user_messages: 0,
        requests_without_recorded_content: 0,
        request_details_unavailable: 1,
        session_results_truncated: false,
      },
      sessions: [
        {
          session_id: "session-1",
          request_samples: [
            {
              request_id: "request-1",
              content_status: "unavailable",
              sample_reasons: ["highest_spend", "earliest_sampled", "latest_sampled"],
            },
          ],
        },
      ],
    });
    expect(withoutScope.limitations.join(" ")).toContain("No business scope was supplied");

    const withScope = analyzeUserWorkload({ ...baseInput, businessScope: "  仅用于 billing 模块开发  " });
    expect(withScope).toMatchObject({
      scope_provided: true,
      business_scope: "仅用于 billing 模块开发",
    });
    expect(withScope.limitations.join(" ")).toContain("Compare observed work with it");
  });

  it("deduplicates sessions shared by multiple API keys before limiting the sample", () => {
    const sessions = [
      { ...session, session_id: "session-other", spend_usd: 40 },
      { ...session, spend_usd: 30 },
      { ...session, spend_usd: 20 },
      { ...session, session_id: "session-2", spend_usd: 10 },
    ];

    expect(uniqueWorkloadSessions(sessions, 3)).toEqual([
      { ...session, spend_usd: 50, request_count: 8 },
      { ...session, session_id: "session-other", spend_usd: 40 },
      { ...session, session_id: "session-2", spend_usd: 10 },
    ]);
  });
});
