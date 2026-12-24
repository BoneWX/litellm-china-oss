import { zodFunction } from "openai/helpers/zod";
import { v4 as uuidv4 } from "uuid";
import { z } from "zod";
import { apiClient } from "@/components/networking";
import { ApiError } from "@/lib/http/client";
import type { components } from "@/lib/http/schema";
import {
  analyzeUserSpendAnomalies,
  previousPeriod,
  sessionAggregateSchema,
  summarizeSessionDetail,
  summarizeSessionPortfolio,
  type SessionDetail,
  type SessionPortfolio,
} from "./spendAnalysis";
import { generatedKey, projectToolResult, type ResultKind } from "./toolResults";
import {
  buildUsageChart,
  monthlyUsageChartSource,
  usageChartRequestSchema,
  usageChartSource,
  type UsageChart,
  type UsageChartSource,
} from "./usageChart";
import {
  analyzeUserWorkload,
  selectWorkloadRequests,
  WORKLOAD_BUSINESS_SCOPE_CHARACTERS,
  WORKLOAD_REQUEST_SCAN_LIMIT,
  workloadDetailWindow,
  workloadSessionSummary,
  uniqueWorkloadSessions,
  type WorkloadSessionSummary,
} from "./workloadAnalysis";

export interface LiteAdminAction {
  id: string;
  name: string;
  title: string;
  arguments: Record<string, unknown>;
  destructive: boolean;
}

export type ActionResult = { status: "completed"; key?: string } | { status: "unknown"; message: string };

export type AriaAccess =
  | { mode: "admin"; licensed: boolean }
  | { mode: "usage"; scope: { type: "global" } | { type: "user"; userId: string } };

export interface OperationContext {
  access: AriaAccess;
  accessToken: string;
  signal: AbortSignal;
  assertCurrent: () => void;
  beforeTool: () => void;
  confirm: (action: LiteAdminAction) => Promise<boolean>;
  onResult: (action: LiteAdminAction, result: ActionResult) => void;
  onChart: (chart: UsageChart) => void;
}

type Schemas = components["schemas"];
const text = z.string().min(1).max(200);
const hash = z.string().regex(/^[a-f0-9]{64}$/i, "Use the key hash from a lookup, not a raw API key.");
const optional = <Schema extends z.ZodType<unknown>>(schema: Schema) => schema.nullable();
type NullsStripped<T> = { [K in keyof T]: Exclude<T[K], null> };
const stripNulls = <T extends Record<string, unknown>>(args: T): NullsStripped<T> =>
  Object.fromEntries(
    Object.entries(args).map(([key, value]) => [key, value === null ? undefined : value]),
  ) as NullsStripped<T>;
const optionalText = optional(text);
const businessScope = optional(z.string().trim().min(1).max(WORKLOAD_BUSINESS_SCOPE_CHARACTERS));
const amount = optional(z.number().finite().nonnegative());
const limit = optional(z.number().int().nonnegative());
const models = optional(z.array(text).max(50));
const page = z.number().int().min(1);
const pageSize = z.number().int().min(1).max(50);
const limits = { max_budget: amount, budget_duration: optionalText, rpm_limit: limit, tpm_limit: limit };
const keyFields = {
  key_alias: optionalText,
  team_id: optionalText,
  user_id: optionalText,
  models,
  ...limits,
  budget_id: optionalText,
  duration: optionalText,
};
const teamFields = { team_alias: optionalText, organization_id: optionalText, models, ...limits };
const userFields = {
  user_email: optional(z.email().max(200)),
  user_alias: optionalText,
  user_role: optional(z.enum(["proxy_admin", "proxy_admin_viewer", "internal_user", "internal_user_viewer"])),
  models,
  ...limits,
};
const object = <Shape extends z.ZodRawShape>(shape: Shape) => z.strictObject(shape);
const dated = <Shape extends z.ZodRawShape>(shape: Shape) =>
  object({ start_date: z.iso.date(), end_date: z.iso.date(), ...shape }).refine((value: Record<string, unknown>) => {
    if (typeof value.start_date !== "string" || typeof value.end_date !== "string") return false;
    const days = (Date.parse(value.end_date) - Date.parse(value.start_date)) / 86_400_000;
    return days >= 0 && days <= 366;
  }, "Choose an ordered date range of at most 366 days.");
const MAX_MONTHLY_USAGE_MONTHS = 36;
const monthlyDated = <Shape extends z.ZodRawShape>(shape: Shape) =>
  object({ start_date: z.iso.date(), end_date: z.iso.date(), ...shape }).refine((value: Record<string, unknown>) => {
    if (typeof value.start_date !== "string" || typeof value.end_date !== "string") return false;
    if (value.end_date < value.start_date) return false;
    const [startYear, startMonth] = value.start_date.split("-").map(Number);
    const [endYear, endMonth] = value.end_date.split("-").map(Number);
    return (endYear - startYear) * 12 + endMonth - startMonth + 1 <= MAX_MONTHLY_USAGE_MONTHS;
  }, `Choose an ordered date range of at most ${MAX_MONTHLY_USAGE_MONTHS} calendar months.`);

const keysListFields = {
  page,
  page_size: pageSize,
  search: optionalText,
  team_id: optionalText,
  user_id: optionalText,
};
const teamsListFields = { page, page_size: pageSize, search: optionalText, organization_id: optionalText };
const teamMemberAddFields = {
  team_id: text,
  member: object({ user_id: text, role: z.enum(["admin", "user"]) }),
  max_budget_in_team: amount,
  budget_duration: optionalText,
};
const teamMemberUpdateFields = {
  team_id: text,
  user_id: text,
  role: optional(z.enum(["admin", "user"])),
  max_budget_in_team: amount,
  budget_duration: optionalText,
  rpm_limit: limit,
  tpm_limit: limit,
};
const spendReportFields = {
  group_by: z.enum(["team", "customer", "api_key"]),
  api_key: optional(hash),
  team_id: optionalText,
  internal_user_id: optionalText,
  customer_id: optionalText,
};
const requestLogsFields = {
  page,
  page_size: pageSize,
  request_id: optionalText,
  team_id: optionalText,
  user_id: optionalText,
  model: optionalText,
  status_filter: optional(z.enum(["success", "failure"])),
};
const ANALYSIS_PAGE_SIZE = 200;
const ANALYSIS_SESSION_PAGE_SIZE = 100;
const MAX_SESSION_PAGES = 5;
const sessionPageInfoSchema = z.object({
  total_pages: z.number().int().nonnegative().nullish(),
  summary: sessionAggregateSchema.nullish(),
});

function logWindow(range: { start_date: string; end_date: string }) {
  return {
    start_date: `${range.start_date} 00:00:00`,
    end_date: `${range.end_date} 23:59:59.999999`,
  };
}

export function createLiteAdminOperations(context: OperationContext) {
  const usageSources = new Map<string, UsageChartSource>();
  const active = () => {
    context.signal.throwIfAborted();
    context.assertCurrent();
  };
  const auth = { accessToken: context.accessToken, signal: context.signal };
  const sessionLogPages = async (
    range: { start_date: string; end_date: string },
    userId: string,
    sessionId: string | undefined,
    maxPages = MAX_SESSION_PAGES,
  ) => {
    const endpoint = sessionId ? "/spend/logs/session/ui" : "/spend/logs/ui";
    const query = sessionId
      ? {
          session_id: sessionId,
          user_id: userId,
          start_date: range.start_date,
          end_date: range.end_date,
          page_size: ANALYSIS_SESSION_PAGE_SIZE,
        }
      : {
          ...logWindow(range),
          user_id: userId,
          page_size: ANALYSIS_PAGE_SIZE,
          sort_by: "startTime",
          sort_order: "desc",
          group_by_session: true,
          scope_session_totals: true,
          require_session_id: true,
        };
    const first = await apiClient.get<unknown>(endpoint, {
      ...auth,
      query: { ...query, page: 1, ...(sessionId ? { include_summary: true } : {}) },
    });
    active();
    const firstInfo = sessionPageInfoSchema.parse(first);
    const pageCount = Math.min(Math.max(1, maxPages), Math.max(1, firstInfo.total_pages ?? 1));
    const remaining = await Promise.all(
      Array.from({ length: pageCount - 1 }, (_, index) =>
        apiClient.get<unknown>(endpoint, { ...auth, query: { ...query, page: index + 2 } }),
      ),
    );
    active();
    return { pages: [first, ...remaining], summary: firstInfo.summary ?? null };
  };
  const chartDefinition = {
    name: "render_usage_chart",
    description:
      "Show one chart with the answer using the source_id of a successful usage lookup in this turn. Choose daily_spend for daily spend, monthly_spend for a monthly comparison, model_spend or provider_spend for cost comparisons, daily_requests or daily_tokens for trends, or token_breakdown for input/output/cache analysis. Values come directly from that lookup. Follow with a short explanation, not a duplicate table. A later chart replaces the earlier chart for this answer. Read-only.",
    parameters: usageChartRequestSchema,
    function: (rawArgs: unknown) => {
      active();
      context.beforeTool();
      const args = usageChartRequestSchema.parse(rawArgs);
      const source = usageSources.get(args.source_id);
      if (!source) return { success: false, message: "Fetch usage first and use the source_id from that result." };
      const chart = buildUsageChart(source, args.view);
      if (!chart)
        return { success: false, message: "No recorded data is available for this chart. Explain that in text." };
      context.onChart(chart);
      return { success: true, chart };
    },
  };
  const renderChart = zodFunction(chartDefinition);
  const operation =
    (mode: "read" | "write" | "delete", kind: ResultKind, extraArguments?: Record<string, unknown>) =>
    <Schema extends z.ZodType<Record<string, unknown>>>(
      name: string,
      title: string,
      schema: Schema,
      execute: (args: NullsStripped<z.output<Schema>>) => Promise<unknown>,
    ) => {
      const definition = {
        name,
        description: `${title}. Null means omitted or unchanged. ${mode === "read" ? "Read-only." : "Requires the administrator to review and confirm the change."}`,
        parameters: schema,
        function: async (rawArgs: unknown) => {
          const args = stripNulls(rawArgs as z.output<Schema>);
          active();
          context.beforeTool();
          const action: LiteAdminAction | undefined =
            mode === "read"
              ? undefined
              : {
                  id: uuidv4(),
                  name,
                  title,
                  arguments: {
                    ...Object.fromEntries(Object.entries(args).filter(([, value]) => value !== undefined)),
                    ...extraArguments,
                  },
                  destructive: mode === "delete",
                };
          if (action) {
            const approved = await context.confirm(action);
            active();
            if (!approved) throw new Error("Action cancelled. No change was sent.");
          }
          const outcome = await Promise.resolve()
            .then(() => {
              active();
              return execute({ ...args, ...extraArguments } as NullsStripped<z.output<Schema>>);
            })
            .then(
              (value) => ({ ok: true, value }) as const,
              (error: unknown) => ({ ok: false, error }) as const,
            );
          active();
          if (!outcome.ok) {
            if (action) {
              const result: ActionResult = {
                status: "unknown",
                message: "The change could not be verified. Check the resource before trying again.",
              };
              context.onResult(action, result);
              throw new Error(result.message);
            }
            return {
              operation: name,
              success: false,
              status: outcome.error instanceof ApiError ? outcome.error.status : undefined,
              message: "The gateway could not complete this lookup.",
            };
          }
          const key = name === "key_create" || name === "user_create" ? generatedKey(outcome.value) : undefined;
          if (action) context.onResult(action, { status: "completed", ...(key ? { key } : {}) });
          const result = projectToolResult(kind, outcome.value, [context.accessToken, ...(key ? [key] : [])]);
          let reportScope: "Gateway usage" | "All teams" | "All tags" = "Gateway usage";
          if (name === "get_team_usage_data") reportScope = "All teams";
          if (name === "get_tag_usage_data") reportScope = "All tags";
          const source = (() => {
            if (kind === "usage") return usageChartSource(result, args, context.access, reportScope);
            if (kind === "monthly_usage") return monthlyUsageChartSource(result, args, context.access);
            return undefined;
          })();
          const sourceId = source ? uuidv4() : undefined;
          if (source && sourceId) usageSources.set(sourceId, source);
          return {
            operation: name,
            success: true,
            result,
            ...(sourceId ? { source_id: sourceId } : {}),
          };
        },
      };
      return zodFunction(definition);
    };

  if (context.access.mode === "usage" && context.access.scope.type === "user") {
    const userId = context.access.scope.userId;
    return [
      renderChart,
      operation("read", "usage")(
        "get_usage_data",
        "View your dated usage totals, daily trends, and top models, providers and keys with prompt, completion, cache-read and cache-creation token counts when available. Do not add cache counts to total_tokens",
        dated({}),
        (a) => {
          if (!userId.trim()) throw new Error("A signed-in user is required to query usage.");
          return apiClient.get<unknown>("/user/daily/activity/aggregated", {
            ...auth,
            query: { ...a, user_id: userId, api_key_limit: 20 },
          });
        },
      ),
      operation("read", "monthly_usage")(
        "get_monthly_usage_comparison",
        "Compare monthly spend, requests, tokens and leading model changes over up to 36 calendar months. Use this once for multi-month or start-to-date comparisons instead of repeating get_usage_data for each month",
        monthlyDated({}),
        (a) => {
          if (!userId.trim()) throw new Error("A signed-in user is required to query usage.");
          return apiClient.get<unknown>("/aria/usage/monthly-comparison", {
            ...auth,
            query: { ...a, user_id: userId },
          });
        },
      ),
    ];
  }

  const usageOperations = [
    renderChart,
    operation("read", "usage")(
      "get_usage_data",
      "View dated global or user usage totals, daily trends, and top models, providers and keys with prompt, completion, cache-read and cache-creation token counts when available. Do not add cache counts to total_tokens",
      dated({ user_id: optionalText }),
      (a) => apiClient.get<unknown>("/user/daily/activity/aggregated", { ...auth, query: { ...a, api_key_limit: 20 } }),
    ),
    operation("read", "monthly_usage")(
      "get_monthly_usage_comparison",
      "Compare monthly spend, requests, tokens and leading model changes over up to 36 calendar months. Use this once for multi-month or start-to-date comparisons instead of repeating get_usage_data for each month",
      monthlyDated({ user_id: optionalText }),
      (a) => apiClient.get<unknown>("/aria/usage/monthly-comparison", { ...auth, query: a }),
    ),
    operation("read", "usage")(
      "get_team_usage_data",
      "View dated usage by team, including model and provider breakdowns with prompt, completion, cache-read and cache-creation token counts when available. Do not add cache counts to total_tokens. Omit team_ids for all teams",
      dated({ team_ids: optionalText }),
      (a) => apiClient.get<unknown>("/team/daily/activity/aggregated", { ...auth, query: { ...a, api_key_limit: 20 } }),
    ),
    operation("read", "usage")(
      "get_tag_usage_data",
      "View dated usage by tag, including model and provider breakdowns with prompt, completion, cache-read and cache-creation token counts when available. Do not add cache counts to total_tokens. Omit tags for all tags",
      dated({ tags: optionalText }),
      (a) => apiClient.get<unknown>("/tag/daily/activity/aggregated", { ...auth, query: { ...a, api_key_limit: 20 } }),
    ),
  ];
  if (context.access.mode === "usage") return usageOperations;

  const licensedSpendOperations = context.access.licensed
    ? [
        operation("read", "spend")(
          "spend_report",
          "View spend by date and group (requires an enterprise license)",
          dated(spendReportFields),
          (a) => apiClient.get<unknown>("/global/spend/report", { ...auth, query: a }),
        ),
        operation("read", "spend")(
          "team_spend_report",
          "View a team's spend by model and key (requires an enterprise license)",
          dated({ team_id: text }),
          (a) => apiClient.get<unknown>("/team/spend/report", { ...auth, query: a }),
        ),
        operation("read", "spend")(
          "key_spend_report",
          "View a key's spend by model (requires an enterprise license)",
          dated({ api_key: hash }),
          (a) => apiClient.get<unknown>("/key/spend/report", { ...auth, query: a }),
        ),
      ]
    : [];

  return [
    operation("read", "key")("keys_list", "List virtual keys", object(keysListFields), (a) =>
      apiClient.get<unknown>("/key/list", {
        ...auth,
        query: {
          page: a.page,
          size: a.page_size,
          search: a.search,
          team_id: a.team_id,
          user_id: a.user_id,
          return_full_object: true,
        },
      }),
    ),
    operation("read", "key")("key_info", "View a virtual key", object({ key: hash }), (a) =>
      apiClient.get<unknown>("/key/info", { ...auth, query: a }),
    ),
    operation("write", "key")("key_create", "Create a virtual key", object(keyFields), (a) =>
      apiClient.post<unknown>("/key/generate", { ...auth, body: a satisfies Partial<Schemas["GenerateKeyRequest"]> }),
    ),
    operation("write", "key")("key_update", "Update a virtual key", object({ key: hash, ...keyFields }), (a) =>
      apiClient.post<unknown>("/key/update", { ...auth, body: a satisfies Partial<Schemas["UpdateKeyRequest"]> }),
    ),
    operation("write", "key", { team_id: null })(
      "key_detach_from_team",
      "Remove a virtual key from its team without deleting the key",
      object({ key: hash }),
      (a) =>
        apiClient.post<unknown>("/key/update", { ...auth, body: a satisfies Partial<Schemas["UpdateKeyRequest"]> }),
    ),
    operation("delete", "key")(
      "key_delete",
      "Delete virtual keys",
      object({ keys: z.array(hash).min(1).max(20) }),
      (a) => apiClient.post<unknown>("/key/delete", { ...auth, body: a satisfies Schemas["KeyRequest"] }),
    ),
    operation("write", "key")("key_block", "Block a virtual key", object({ key: hash }), (a) =>
      apiClient.post<unknown>("/key/block", { ...auth, body: a satisfies Schemas["BlockKeyRequest"] }),
    ),
    operation("write", "key")("key_unblock", "Unblock a virtual key", object({ key: hash }), (a) =>
      apiClient.post<unknown>("/key/unblock", { ...auth, body: a satisfies Schemas["BlockKeyRequest"] }),
    ),
    operation("read", "team")("teams_list", "List teams", object(teamsListFields), (a) =>
      apiClient.get<unknown>("/v2/team/list", { ...auth, query: a }),
    ),
    operation("read", "team")("team_info", "View a team and its members", object({ team_id: text }), (a) =>
      apiClient.get<unknown>("/team/info", { ...auth, query: { ...a, key_limit: 20 } }),
    ),
    operation("write", "team")("team_create", "Create a team", object(teamFields), (a) =>
      apiClient.post<unknown>("/team/new", { ...auth, body: a satisfies Partial<Schemas["NewTeamRequest"]> }),
    ),
    operation("write", "team")("team_update", "Update a team", object({ team_id: text, ...teamFields }), (a) =>
      apiClient.post<unknown>("/team/update", { ...auth, body: a satisfies Schemas["UpdateTeamRequest"] }),
    ),
    operation("delete", "team")(
      "team_delete",
      "Delete teams",
      object({ team_ids: z.array(text).min(1).max(20) }),
      (a) => apiClient.post<unknown>("/team/delete", { ...auth, body: a satisfies Schemas["DeleteTeamRequest"] }),
    ),
    operation("write", "team")("team_member_add", "Add a team member", object(teamMemberAddFields), (a) =>
      apiClient.post<unknown>("/team/member_add", { ...auth, body: a satisfies Schemas["TeamMemberAddRequest"] }),
    ),
    operation("write", "team")("team_member_update", "Update a team member", object(teamMemberUpdateFields), (a) =>
      apiClient.post<unknown>("/team/member_update", {
        ...auth,
        body: a satisfies Schemas["TeamMemberUpdateRequest"],
      }),
    ),
    operation("delete", "team")(
      "team_member_delete",
      "Remove a team member",
      object({ team_id: text, user_id: text }),
      (a) =>
        apiClient.post<unknown>("/team/member_delete", {
          ...auth,
          body: a satisfies Schemas["TeamMemberDeleteRequest"],
        }),
    ),
    operation("read", "user")(
      "users_list",
      "List users",
      object({ page, page_size: pageSize, search: optionalText }),
      (a) => apiClient.get<unknown>("/user/list", { ...auth, query: a }),
    ),
    operation("read", "user")("user_info", "View a user", object({ user_id: text }), (a) =>
      apiClient.get<unknown>("/v2/user/info", { ...auth, query: a }),
    ),
    operation("write", "user", { auto_create_key: false })(
      "user_create",
      "Create a user without a key",
      object({ user_id: optionalText, ...userFields }),
      (a) => apiClient.post<unknown>("/user/new", { ...auth, body: a satisfies Partial<Schemas["NewUserRequest"]> }),
    ),
    operation("write", "user")("user_update", "Update a user", object({ user_id: text, ...userFields }), (a) =>
      apiClient.post<unknown>("/user/update", { ...auth, body: a satisfies Partial<Schemas["UpdateUserRequest"]> }),
    ),
    operation("delete", "user")(
      "user_delete",
      "Delete users",
      object({ user_ids: z.array(text).min(1).max(20) }),
      (a) => apiClient.post<unknown>("/user/delete", { ...auth, body: a satisfies Schemas["DeleteUserRequest"] }),
    ),
    operation("read", "budget")(
      "budgets_list",
      "List budgets",
      object({ page, page_size: pageSize, search: optionalText }),
      (a) =>
        apiClient.get<unknown>("/management/v1/budgets", {
          ...auth,
          query: { page: a.page, page_size: a.page_size, q: a.search },
        }),
    ),
    operation("read", "budget")("budget_info", "View budgets", object({ budgets: z.array(text).min(1).max(20) }), (a) =>
      apiClient.post<unknown>("/budget/info", { ...auth, body: a satisfies Schemas["BudgetRequest"] }),
    ),
    operation("write", "budget")(
      "budget_create",
      "Create a budget",
      object({ budget_id: optionalText, ...limits }),
      (a) => apiClient.post<unknown>("/budget/new", { ...auth, body: a satisfies Schemas["BudgetNewRequest"] }),
    ),
    operation("write", "budget")("budget_update", "Update a budget", object({ budget_id: text, ...limits }), (a) =>
      apiClient.post<unknown>("/budget/update", { ...auth, body: a satisfies Schemas["BudgetNewRequest"] }),
    ),
    operation("delete", "budget")("budget_delete", "Delete a budget", object({ id: text }), (a) =>
      apiClient.post<unknown>("/budget/delete", { ...auth, body: a satisfies Schemas["BudgetDeleteRequest"] }),
    ),
    ...licensedSpendOperations,
    ...usageOperations,
    operation("read", "log")(
      "request_logs",
      "List request cost, timing and status, excluding prompts and responses",
      dated(requestLogsFields),
      (a) =>
        apiClient.get<unknown>("/spend/logs/ui", {
          ...auth,
          query: { ...a, ...logWindow(a) },
        }),
    ),
    operation("read", "analysis")(
      "analyze_user_spend_anomalies",
      "Analyze one user's spending against the preceding period of equal length using usage aggregates and bounded request metadata, excluding prompts and responses. Use this for cost growth, context size, cache reuse, concentration, failed requests and provider routing questions. Statistical signals are review prompts, not proof of misuse",
      dated({ user_id: text }),
      async (a) => {
        const comparisonPeriod = previousPeriod(a);
        const window = logWindow(a);
        const baseLogQuery = {
          ...window,
          user_id: a.user_id,
          page: 1,
          sort_order: "desc",
        };
        const [currentUsage, previousUsage, topSpend, topTokens, recentLogs, invalidModelLogs] = await Promise.all([
          apiClient.get<unknown>("/user/daily/activity/aggregated", {
            ...auth,
            query: { ...a, api_key_limit: 20 },
          }),
          apiClient.get<unknown>("/user/daily/activity/aggregated", {
            ...auth,
            query: { ...comparisonPeriod, user_id: a.user_id, api_key_limit: 20 },
          }),
          apiClient.get<unknown>("/spend/logs/ui", {
            ...auth,
            query: { ...baseLogQuery, sort_by: "spend", page_size: 100 },
          }),
          apiClient.get<unknown>("/spend/logs/ui", {
            ...auth,
            query: { ...baseLogQuery, sort_by: "total_tokens", page_size: 100 },
          }),
          apiClient.get<unknown>("/spend/logs/ui", {
            ...auth,
            query: { ...baseLogQuery, sort_by: "startTime", page_size: ANALYSIS_PAGE_SIZE },
          }),
          apiClient.get<unknown>("/spend/logs/ui", {
            ...auth,
            query: { ...baseLogQuery, sort_by: "spend", page_size: 50, model: "unknown-model" },
          }),
        ]);
        active();
        return analyzeUserSpendAnomalies({
          userId: a.user_id,
          period: { start_date: a.start_date, end_date: a.end_date },
          comparisonPeriod,
          currentUsage,
          previousUsage,
          topSpend,
          topTokens,
          recentLogs,
          invalidModelLogs,
        });
      },
    ),
    operation("read", "analysis")(
      "get_session_cost_summary",
      "Rank a user's most expensive sessions in a date range, or inspect one exact session_id to summarize request count, spend, input and output tokens, cache reuse, failures, model or provider switching and a bounded request-metadata timeline. Omit session_id to rank sessions. Prompts and responses are excluded",
      dated({ user_id: text, session_id: optionalText }),
      async (a) => {
        const { pages, summary } = await sessionLogPages(a, a.user_id, a.session_id);
        if (a.session_id) {
          return {
            user_id: a.user_id,
            period: { start_date: a.start_date, end_date: a.end_date },
            ...summarizeSessionDetail(
              pages,
              a.session_id,
              {
                userId: a.user_id,
                period: { start_date: a.start_date, end_date: a.end_date },
              },
              summary,
            ),
          };
        }
        return {
          user_id: a.user_id,
          period: { start_date: a.start_date, end_date: a.end_date },
          ...summarizeSessionPortfolio(pages),
        };
      },
    ),
    operation("read", "workload")(
      "analyze_user_workload",
      "Explain why a user's usage is expensive by ranking their highest-spend sessions, selecting a bounded sample of expensive requests and reading stored user-role message excerpts from those requests. Optionally compare the observed work with an administrator-supplied business scope. System, developer, assistant, tool and response content are excluded. Samples may be unavailable when prompt storage was disabled, and the result is not an exhaustive review",
      dated({ user_id: text, session_id: optionalText, business_scope: businessScope }),
      async (a) => {
        const scope = { userId: a.user_id, period: { start_date: a.start_date, end_date: a.end_date } };
        let portfolio: SessionPortfolio | null = null;
        let sessionDetail: SessionDetail | null = null;
        let sessions: readonly WorkloadSessionSummary[];
        if (a.session_id) {
          const { pages, summary } = await sessionLogPages(a, a.user_id, a.session_id, 1);
          sessionDetail = summarizeSessionDetail(pages, a.session_id, scope, summary);
          sessions = sessionDetail.found ? [workloadSessionSummary(sessionDetail)] : [];
        } else {
          const { pages } = await sessionLogPages(a, a.user_id, undefined);
          portfolio = summarizeSessionPortfolio(pages, Number.POSITIVE_INFINITY);
          sessions = uniqueWorkloadSessions(portfolio.top_sessions.map(workloadSessionSummary));
        }
        const evidence = await Promise.all(
          sessions.map(async (session) => {
            const page = await apiClient.get<unknown>("/spend/logs/ui", {
              ...auth,
              query: {
                ...logWindow(a),
                user_id: a.user_id,
                search: session.session_id,
                page: 1,
                page_size: WORKLOAD_REQUEST_SCAN_LIMIT,
                sort_by: "spend",
                sort_order: "desc",
              },
            });
            active();
            const selection = selectWorkloadRequests(page, session.session_id, a);
            const details = await Promise.all(
              selection.requests.map(async ({ request }) => {
                try {
                  const window = workloadDetailWindow(request.start_time);
                  const payload = await apiClient.get<unknown>(
                    `/spend/logs/ui/${encodeURIComponent(request.request_id)}`,
                    { ...auth, ...(window ? { query: window } : {}) },
                  );
                  active();
                  return { request_id: request.request_id, payload };
                } catch {
                  active();
                  return { request_id: request.request_id, payload: null };
                }
              }),
            );
            return { session, selection, details };
          }),
        );
        return analyzeUserWorkload({
          userId: a.user_id,
          period: { start_date: a.start_date, end_date: a.end_date },
          requestedSessionId: a.session_id ?? null,
          businessScope: a.business_scope ?? null,
          portfolio,
          sessionDetail,
          evidence,
        });
      },
    ),
  ];
}
