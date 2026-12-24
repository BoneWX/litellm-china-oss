import { z } from "zod";
import {
  WORKLOAD_BUSINESS_SCOPE_CHARACTERS,
  WORKLOAD_EXCERPT_CHARACTERS,
  WORKLOAD_REQUESTS_PER_SESSION,
  WORKLOAD_SESSION_LIMIT,
  WORKLOAD_USER_MESSAGES_PER_REQUEST,
} from "./workloadAnalysis";

export type ResultKind =
  | "key"
  | "team"
  | "user"
  | "budget"
  | "spend"
  | "usage"
  | "monthly_usage"
  | "log"
  | "analysis"
  | "workload";

const limitedList = <Schema extends z.ZodType<unknown>>(schema: Schema, limit = 50) =>
  z.preprocess((value) => (Array.isArray(value) ? value.slice(0, limit) : value), z.array(schema));
const MONTHLY_USAGE_MODEL_CHARACTERS = 200;
const MONTHLY_USAGE_RESULT_CHARACTERS = 64_000;

function sumKnownTokenCounts(left: number | null | undefined, right: number | null | undefined): number | undefined {
  return left == null || right == null ? undefined : left + right;
}

export function generatedKey(value: unknown): string | undefined {
  const result = z.object({ key: z.string().min(1) }).safeParse(value);
  return result.success ? result.data.key : undefined;
}

export function projectToolResult(kind: ResultKind, value: unknown, secrets: readonly string[]): unknown {
  const redactText = (input: string, maxLength = 400): string =>
    secrets
      .filter(Boolean)
      .reduce((safe, secret) => safe.split(secret).join("[redacted]"), input)
      .replace(/\bsk-[\w-]+/g, "[redacted]")
      .replace(/\bBearer\s+\S+/gi, "[redacted]")
      .slice(0, maxLength);
  const redactValue = (input: unknown): unknown => {
    if (typeof input === "string") return redactText(input);
    if (Array.isArray(input)) return input.map(redactValue);
    if (input !== null && typeof input === "object") {
      return Object.fromEntries(Object.entries(input).map(([key, item]) => [key, redactValue(item)]));
    }
    return input;
  };
  const text = z
    .string()
    .transform((input) => redactText(input))
    .nullish();
  const number = z.number().finite().nullish();
  const hash = z
    .string()
    .regex(/^[a-f0-9]{64}$/i)
    .transform((value) => (secrets.includes(value) ? undefined : value))
    .nullish()
    .catch(undefined);
  const policy = {
    spend: number,
    max_budget: number,
    soft_budget: number,
    budget_id: text,
    budget_duration: text,
    budget_reset_at: text,
    rpm_limit: number,
    tpm_limit: number,
    blocked: z.boolean().nullish(),
    models: limitedList(text).nullish(),
  };
  const pagination = {
    page: number,
    current_page: number,
    page_size: number,
    total: number,
    total_count: number,
    total_pages: number,
  };
  const keyFields = {
    ...policy,
    token: hash,
    key_hash: hash,
    key_alias: text,
    key_name: text,
    team_id: text,
    user_id: text,
    organization_id: text,
    expires: text,
  };
  const key = z.object(keyFields);
  const memberFields = {
    user_id: text,
    user_email: text,
    role: text,
    spend: number,
    max_budget_in_team: number,
  };
  const member = z.object(memberFields);
  const teamFields = {
    ...policy,
    team_id: text,
    team_alias: text,
    organization_id: text,
    members_with_roles: limitedList(member).nullish(),
  };
  const team = z.object(teamFields);
  const userFields = {
    ...policy,
    user_id: text,
    user_alias: text,
    user_email: text,
    user_role: text,
    teams: limitedList(text).nullish(),
  };
  const user = z.object(userFields);
  const budget = z.object({ ...policy, created_at: text, updated_at: text });
  const costsFields = {
    model: text,
    api_key: hash,
    spend: number,
    total_spend: number,
    total_cost: number,
    total_tokens: number,
    total_input_tokens: number,
    total_output_tokens: number,
  };
  const costs = z.object(costsFields);
  const spendGroupFields = {
    team_id: text,
    team_alias: text,
    team_name: text,
    customer: text,
    metadata: limitedList(costs, 10).nullish(),
    model_details: limitedList(costs, 10).nullish(),
  };
  const spendGroup = costs.extend(spendGroupFields);
  const spendFields = {
    group_by_day: text,
    date: text,
    teams: limitedList(spendGroup, 10).nullish(),
    customers: limitedList(spendGroup, 10).nullish(),
  };
  const spend = spendGroup.extend(spendFields);
  const logFields = {
    request_id: text,
    model: text,
    model_id: text,
    custom_llm_provider: text,
    team_id: text,
    user: text,
    session_id: text,
    call_type: text,
    status: text,
    spend: number,
    total_tokens: number,
    prompt_tokens: number,
    completion_tokens: number,
    startTime: text,
    endTime: text,
    request_duration_ms: number,
    ttft_ms: number,
    cache_hit: z.union([text, z.boolean()]),
    session_total_count: number,
    session_total_spend: number,
    session_total_duration_ms: number,
    session_cache_hit_count: number,
    session_total_prompt_tokens: number,
    session_total_completion_tokens: number,
    session_total_tokens: number,
  };
  const log = z.object(logFields);
  const usageMetricFields = {
    spend: z.number().finite(),
    api_requests: z.number().finite(),
    total_tokens: z.number().finite(),
    prompt_tokens: number,
    completion_tokens: number,
    cache_read_input_tokens: number,
    cache_creation_input_tokens: number,
  };
  const usageMetrics = z.object(usageMetricFields);
  const usageEntry = z.object({
    metrics: usageMetrics,
    metadata: z.object({ key_alias: text, team_alias: text }).optional(),
  });
  const usageBreakdown = z.record(z.string(), usageEntry).optional();
  const usageBreakdownFields = {
    models: usageBreakdown,
    providers: usageBreakdown,
    entities: usageBreakdown,
    api_keys: usageBreakdown,
  };
  const usageMetadataFields = {
    total_spend: number,
    total_api_requests: number,
    total_tokens: number,
    total_prompt_tokens: number,
    total_completion_tokens: number,
    total_cache_read_input_tokens: number,
    total_cache_creation_input_tokens: number,
    total_successful_requests: number,
    total_failed_requests: number,
    total_api_keys: number,
    api_key_limit: number,
  };
  const usage = z
    .object({
      results: z
        .array(
          z.object({
            date: text,
            metrics: usageMetrics,
            breakdown: z.object(usageBreakdownFields).optional(),
          }),
        )
        .max(367),
      metadata: z.object(usageMetadataFields).optional(),
    })
    .transform(({ results, metadata }) => {
      const top = (dimension: "models" | "providers" | "entities" | "api_keys") => {
        const totals = new Map<string, z.infer<typeof usageEntry>>();
        for (const day of results) {
          for (const [name, entry] of Object.entries(day.breakdown?.[dimension] ?? {})) {
            const previous = totals.get(name)?.metrics;
            totals.set(name, {
              metadata: entry.metadata,
              metrics: previous
                ? {
                    spend: previous.spend + entry.metrics.spend,
                    api_requests: previous.api_requests + entry.metrics.api_requests,
                    total_tokens: previous.total_tokens + entry.metrics.total_tokens,
                    prompt_tokens: sumKnownTokenCounts(previous.prompt_tokens, entry.metrics.prompt_tokens),
                    completion_tokens: sumKnownTokenCounts(previous.completion_tokens, entry.metrics.completion_tokens),
                    cache_read_input_tokens: sumKnownTokenCounts(
                      previous.cache_read_input_tokens,
                      entry.metrics.cache_read_input_tokens,
                    ),
                    cache_creation_input_tokens: sumKnownTokenCounts(
                      previous.cache_creation_input_tokens,
                      entry.metrics.cache_creation_input_tokens,
                    ),
                  }
                : entry.metrics,
            });
          }
        }
        return [...totals.entries()]
          .sort(([, a], [, b]) => b.metrics.spend - a.metrics.spend)
          .slice(0, 20)
          .map(([name, entry]) => ({
            name: dimension === "api_keys" ? hash.parse(name) ?? "[redacted]" : text.parse(name),
            alias: entry.metadata?.key_alias ?? entry.metadata?.team_alias,
            ...entry.metrics,
          }));
      };
      return {
        totals: metadata,
        daily: results.map(({ date, metrics }) => ({ date, ...metrics })),
        breakdown_limit: 20,
        top_models: top("models"),
        top_providers: top("providers"),
        top_entities: top("entities"),
        top_api_keys: top("api_keys"),
      };
    });
  const monthlyModelName = z.string().transform((input) => redactText(input, MONTHLY_USAGE_MODEL_CHARACTERS));
  const monthlyUsageModel = z.object({
    model: monthlyModelName,
    spend_usd: z.number().finite(),
    spend_share_percent: number,
    spend_change_percent: number,
    api_requests: z.number().finite(),
    request_change_percent: number,
    total_tokens: z.number().finite(),
    token_change_percent: number,
  });
  const monthlyUsagePoint = z.object({
    month: text,
    period_start: text,
    period_end: text,
    spend_usd: z.number().finite(),
    spend_change_usd: number,
    spend_change_percent: number,
    api_requests: z.number().finite(),
    request_change_percent: number,
    total_tokens: z.number().finite(),
    token_change_percent: number,
    prompt_tokens: number,
    completion_tokens: number,
    cache_read_input_tokens: number,
    cache_creation_input_tokens: number,
    top_models: limitedList(monthlyUsageModel, 3),
  });
  const monthlyOverallModel = z.object({
    model: monthlyModelName,
    spend_usd: z.number().finite(),
    spend_share_percent: number,
    api_requests: z.number().finite(),
    total_tokens: z.number().finite(),
    first_month: text,
    last_month: text,
    peak_spend_month: text,
    latest_month_spend_change_percent: number,
  });
  const monthlyUsage = z
    .object({
      scope: z.enum(["gateway", "user"]),
      user_id: text,
      period: z.object({
        start_date: text,
        end_date: text,
        month_count: z.number().int().nonnegative(),
      }),
      months: limitedList(monthlyUsagePoint, 36),
      top_models: limitedList(monthlyOverallModel, 6),
    })
    .transform(redactValue);
  const teamEnvelope = {
    ...pagination,
    teams: limitedList(team).optional(),
    team_info: team.optional(),
    keys: limitedList(key).optional(),
    members: limitedList(member).optional(),
  };
  const workloadScopeText = z
    .string()
    .transform((input) => redactText(input, WORKLOAD_BUSINESS_SCOPE_CHARACTERS))
    .nullish();
  const workloadExcerptText = z
    .string()
    .transform((input) => redactText(input, WORKLOAD_EXCERPT_CHARACTERS))
    .nullish();
  const workloadShortText = z
    .string()
    .transform((input) => redactText(input, 64))
    .nullish();
  const workloadIdentifierText = z
    .string()
    .transform((input) => redactText(input, 200))
    .nullish();
  const workloadModelText = z
    .string()
    .transform((input) => redactText(input, 96))
    .nullish();
  const workloadLimitationText = z
    .string()
    .transform((input) => redactText(input, 160))
    .nullish();
  const workloadReason = z.enum(["highest_spend", "earliest_sampled", "latest_sampled"]);
  const workloadContentStatus = z.enum(["recorded", "not_recorded", "no_user_message", "unavailable"]);
  const workloadMessage = z.object({
    selection: z.enum(["only", "longest", "latest", "longest_and_latest"]),
    text: workloadExcerptText,
    original_characters: number,
    truncated: z.boolean(),
  });
  const workloadRequestSample = z.object({
    request_id: workloadIdentifierText,
    start_time: workloadShortText,
    model: workloadModelText,
    provider: workloadModelText,
    status: workloadShortText,
    spend_usd: number,
    total_tokens: number,
    prompt_tokens: number,
    completion_tokens: number,
    input_output_ratio: number,
    cache_hit: z.union([z.boolean(), workloadShortText]),
    duration_ms: number,
    sample_reasons: limitedList(workloadReason, WORKLOAD_REQUESTS_PER_SESSION),
    content_status: workloadContentStatus,
    user_message_count: number,
    omitted_user_messages: number,
    user_messages: limitedList(workloadMessage, WORKLOAD_USER_MESSAGES_PER_REQUEST),
  });
  const workloadSession = z.object({
    session_id: workloadIdentifierText,
    spend_usd: number,
    request_count: number,
    average_prompt_tokens: number,
    models: limitedList(workloadModelText, 3).nullish(),
    candidate_requests_scanned: number,
    candidate_requests_truncated: z.boolean(),
    request_samples: limitedList(workloadRequestSample, WORKLOAD_REQUESTS_PER_SESSION),
  });
  const workload = z.object({
    user_id: text,
    period: z.object({ start_date: text, end_date: text }),
    requested_session_id: workloadIdentifierText,
    requested_session_found: z.boolean().nullish(),
    business_scope: workloadScopeText,
    scope_provided: z.boolean(),
    sampling: z.object({
      sessions_discovered: number,
      sessions_sampled: number,
      requests_sampled: number,
      requests_with_user_messages: number,
      requests_without_recorded_content: number,
      request_details_unavailable: number,
      session_results_truncated: z.boolean().nullish(),
      request_scan_truncated_sessions: number,
    }),
    sessions: limitedList(workloadSession, WORKLOAD_SESSION_LIMIT),
    limitations: limitedList(workloadLimitationText, 8),
  });
  const schemas = {
    key: key.extend({ ...pagination, keys: limitedList(z.union([key, hash])).optional(), info: key.optional() }),
    team: team.extend(teamEnvelope),
    user: user.extend({ ...pagination, users: limitedList(user).optional(), user_info: user.optional() }),
    budget: z.union([
      limitedList(budget),
      budget.extend({ data: limitedList(budget).optional(), meta: z.object(pagination).optional() }),
    ]),
    spend: limitedList(spend),
    usage,
    monthly_usage: monthlyUsage,
    log: z.object({ ...pagination, data: limitedList(log) }),
    analysis: z.unknown().transform(redactValue),
    workload,
  };
  const parsed = schemas[kind].safeParse(value);
  if (!parsed.success)
    return { notice: "The gateway returned an unsupported result shape. Open the resource to inspect it." };
  const maxCharacters = kind === "monthly_usage" ? MONTHLY_USAGE_RESULT_CHARACTERS : 24_000;
  if (JSON.stringify(parsed.data).length > maxCharacters) {
    return { notice: "The result is too large to summarize safely. Use a smaller page or narrower filters." };
  }
  return parsed.data;
}
