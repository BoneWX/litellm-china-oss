import { z } from "zod";
import { sessionFlags, type SessionFlag } from "./sessionFlags";

const nullableNumber = z.number().finite().nullish();
const nullableText = z.string().nullish();
const cacheState = z.union([z.boolean(), z.string()]).nullish();

const usageMetricsSchema = z.object({
  spend: z.number().finite(),
  api_requests: z.number().finite(),
  total_tokens: z.number().finite(),
  prompt_tokens: nullableNumber,
  completion_tokens: nullableNumber,
  cache_read_input_tokens: nullableNumber,
  cache_creation_input_tokens: nullableNumber,
});

const usageReportSchema = z.object({
  results: z.array(
    z.object({
      date: z.string(),
      metrics: usageMetricsSchema,
    }),
  ),
  metadata: z
    .object({
      total_spend: nullableNumber,
      total_api_requests: nullableNumber,
      total_tokens: nullableNumber,
      total_prompt_tokens: nullableNumber,
      total_completion_tokens: nullableNumber,
      total_cache_read_input_tokens: nullableNumber,
      total_cache_creation_input_tokens: nullableNumber,
      total_successful_requests: nullableNumber,
      total_failed_requests: nullableNumber,
    })
    .optional(),
});

const analysisLogSchema = z.object({
  request_id: z.string().min(1),
  api_key: nullableText,
  model: nullableText,
  model_id: nullableText,
  custom_llm_provider: nullableText,
  user: nullableText,
  session_id: nullableText,
  call_type: nullableText,
  status: nullableText,
  spend: nullableNumber,
  total_tokens: nullableNumber,
  prompt_tokens: nullableNumber,
  completion_tokens: nullableNumber,
  startTime: nullableText,
  endTime: nullableText,
  request_duration_ms: nullableNumber,
  ttft_ms: nullableNumber,
  cache_hit: cacheState,
  session_total_count: nullableNumber,
  session_total_spend: nullableNumber,
  session_total_duration_ms: nullableNumber,
  session_cache_hit_count: nullableNumber,
  session_total_prompt_tokens: nullableNumber,
  session_total_completion_tokens: nullableNumber,
  session_total_tokens: nullableNumber,
  session_models: z.array(z.string()).nullish(),
  session_models_truncated: z.boolean().nullish(),
});

const analysisLogPageSchema = z.object({
  data: z.array(analysisLogSchema),
  total: nullableNumber,
  page: nullableNumber,
  page_size: nullableNumber,
  total_pages: nullableNumber,
});
export const sessionAggregateSchema = z.object({
  request_count: z.number().int().nonnegative(),
  spend_usd: z.number().finite(),
  total_tokens: z.number().finite(),
  prompt_tokens: z.number().finite(),
  completion_tokens: z.number().finite(),
  cache_hit_count: z.number().int().nonnegative(),
  failure_count: z.number().int().nonnegative(),
  start_time: nullableText,
  end_time: nullableText,
  models: z.array(z.string()).nullish(),
  providers: z.array(z.string()).nullish(),
});

type AnalysisLog = z.infer<typeof analysisLogSchema>;
type UsageReport = z.infer<typeof usageReportSchema>;
export type SessionAggregate = z.infer<typeof sessionAggregateSchema>;
type SignalSeverity = "info" | "warning" | "high";

export interface SpendSignal {
  code: string;
  severity: SignalSeverity;
  summary: string;
  evidence: Readonly<Record<string, unknown>>;
}

export interface RequestInsight {
  request_id: string;
  start_time: string | null;
  model: string | null;
  provider: string | null;
  session_id: string | null;
  status: string | null;
  spend_usd: number | null;
  total_tokens: number | null;
  prompt_tokens: number | null;
  completion_tokens: number | null;
  input_output_ratio: number | null;
  cache_hit: boolean | null;
  duration_ms: number | null;
}

export interface RequestInsightPage {
  requests: readonly RequestInsight[];
  total: number | null;
  page: number | null;
  page_size: number | null;
  total_pages: number | null;
}

export interface UsagePeriodSummary {
  total_spend_usd: number | null;
  total_requests: number | null;
  failed_requests: number | null;
  successful_requests: number | null;
  failure_rate: number | null;
  average_cost_per_request_usd: number | null;
  total_tokens: number | null;
  prompt_tokens: number | null;
  completion_tokens: number | null;
  cache_read_input_tokens: number | null;
  cache_creation_input_tokens: number | null;
  average_prompt_tokens: number | null;
  average_completion_tokens: number | null;
  input_output_ratio: number | null;
  cache_read_ratio: number | null;
}

export interface SessionInsight {
  session_id: string;
  request_count: number;
  spend_usd: number;
  total_tokens: number;
  prompt_tokens: number;
  completion_tokens: number;
  average_prompt_tokens: number | null;
  input_output_ratio: number | null;
  cache_hit_count: number;
  cache_hit_rate: number;
  models: readonly string[];
  representative_provider: string | null;
  last_activity_at: string | null;
  flags: readonly SessionFlag[];
}

export interface SessionPortfolio {
  sessions_scanned: number;
  total_sessions_reported: number | null;
  pages_scanned: number;
  results_truncated: boolean | null;
  top_sessions: readonly SessionInsight[];
}

export interface SessionDetail {
  found: boolean;
  session_id: string;
  pages_scanned: number;
  results_truncated: boolean | null;
  requests_scanned: number;
  metrics_complete: boolean;
  request_count: number;
  spend_usd: number;
  total_tokens: number;
  prompt_tokens: number;
  completion_tokens: number;
  average_prompt_tokens: number | null;
  maximum_prompt_tokens: number | null;
  input_output_ratio: number | null;
  cache_hit_count: number;
  cache_hit_rate: number;
  failure_count: number;
  failure_rate: number;
  start_time: string | null;
  end_time: string | null;
  models: readonly string[];
  providers: readonly string[];
  flags: readonly SessionFlag[];
  top_requests: readonly RequestInsight[];
  timeline_sample: readonly RequestInsight[];
}

export interface DateRange {
  start_date: string;
  end_date: string;
}

export interface UserSpendAnalysis {
  user_id: string;
  period: DateRange;
  comparison_period: DateRange;
  current: UsagePeriodSummary;
  previous: UsagePeriodSummary;
  spend_change_percent: number | null;
  request_change_percent: number | null;
  top_spend_requests: readonly RequestInsight[];
  token_heavy_requests: readonly RequestInsight[];
  recent_sample: {
    request_count: number;
    prompt_tokens_p50: number | null;
    prompt_tokens_p95: number | null;
    prompt_tokens_p99: number | null;
    spend_usd_p95: number | null;
    cache_hit_rate: number | null;
  };
  signals: readonly SpendSignal[];
  limitations: readonly string[];
}

function rounded(value: number | null | undefined, digits = 4): number | null {
  if (value == null || !Number.isFinite(value)) return null;
  const factor = 10 ** digits;
  return Math.round(value * factor) / factor;
}

function ratio(numerator: number | null | undefined, denominator: number | null | undefined): number | null {
  if (numerator == null || denominator == null || denominator <= 0) return null;
  return rounded(numerator / denominator);
}

function percentChange(current: number | null | undefined, previous: number | null | undefined): number | null {
  if (current == null || previous == null || previous <= 0) return null;
  return rounded(((current - previous) / previous) * 100, 2);
}

function sumRequired(values: readonly number[]): number {
  return values.reduce((total, value) => total + value, 0);
}

function sumKnown(values: readonly (number | null | undefined)[]): number | null {
  if (values.length === 0 || values.some((value) => value == null)) return null;
  return values.reduce<number>((total, value) => total + (value ?? 0), 0);
}

function summarizeUsageReport(report: UsageReport): UsagePeriodSummary {
  const metadata = report.metadata;
  const daily = report.results.map(({ metrics }) => metrics);
  const totalSpend = metadata?.total_spend ?? sumRequired(daily.map(({ spend }) => spend));
  const totalRequests = metadata?.total_api_requests ?? sumRequired(daily.map(({ api_requests }) => api_requests));
  const totalTokens = metadata?.total_tokens ?? sumRequired(daily.map(({ total_tokens }) => total_tokens));
  const promptTokens = metadata?.total_prompt_tokens ?? sumKnown(daily.map(({ prompt_tokens }) => prompt_tokens));
  const completionTokens =
    metadata?.total_completion_tokens ?? sumKnown(daily.map(({ completion_tokens }) => completion_tokens));
  const cacheReadTokens =
    metadata?.total_cache_read_input_tokens ??
    sumKnown(daily.map(({ cache_read_input_tokens }) => cache_read_input_tokens));
  const cacheCreationTokens =
    metadata?.total_cache_creation_input_tokens ??
    sumKnown(daily.map(({ cache_creation_input_tokens }) => cache_creation_input_tokens));
  const failedRequests = metadata?.total_failed_requests ?? null;
  const successfulRequests =
    metadata?.total_successful_requests ??
    (failedRequests == null ? null : Math.max(0, totalRequests - failedRequests));

  return {
    total_spend_usd: rounded(totalSpend, 6),
    total_requests: rounded(totalRequests),
    failed_requests: rounded(failedRequests),
    successful_requests: rounded(successfulRequests),
    failure_rate: ratio(failedRequests, totalRequests),
    average_cost_per_request_usd: ratio(totalSpend, totalRequests),
    total_tokens: rounded(totalTokens),
    prompt_tokens: rounded(promptTokens),
    completion_tokens: rounded(completionTokens),
    cache_read_input_tokens: rounded(cacheReadTokens),
    cache_creation_input_tokens: rounded(cacheCreationTokens),
    average_prompt_tokens: ratio(promptTokens, totalRequests),
    average_completion_tokens: ratio(completionTokens, totalRequests),
    input_output_ratio: ratio(promptTokens, completionTokens),
    cache_read_ratio: ratio(cacheReadTokens, promptTokens),
  };
}

function parseLogPage(value: unknown): z.infer<typeof analysisLogPageSchema> {
  return analysisLogPageSchema.parse(value);
}

function requestCacheHit(value: string | boolean | null | undefined): boolean | null {
  if (value == null) return null;
  return typeof value === "boolean" ? value : value.toLowerCase() === "true";
}

function isFailure(log: AnalysisLog): boolean {
  if (!log.status) return false;
  return !["success", "ok", "completed"].includes(log.status.toLowerCase());
}

function toRequestInsight(log: AnalysisLog): RequestInsight {
  return {
    request_id: log.request_id,
    start_time: log.startTime ?? null,
    model: log.model ?? null,
    provider: log.custom_llm_provider ?? null,
    session_id: log.session_id ?? null,
    status: log.status ?? null,
    spend_usd: rounded(log.spend, 6),
    total_tokens: rounded(log.total_tokens),
    prompt_tokens: rounded(log.prompt_tokens),
    completion_tokens: rounded(log.completion_tokens),
    input_output_ratio: ratio(log.prompt_tokens, log.completion_tokens),
    cache_hit: requestCacheHit(log.cache_hit),
    duration_ms: rounded(log.request_duration_ms),
  };
}

export function parseRequestInsightPage(value: unknown): RequestInsightPage {
  const page = parseLogPage(value);
  return {
    requests: page.data.map(toRequestInsight),
    total: page.total ?? null,
    page: page.page ?? null,
    page_size: page.page_size ?? null,
    total_pages: page.total_pages ?? null,
  };
}

function percentile(values: readonly number[], fraction: number): number | null {
  const sorted = values.filter(Number.isFinite).toSorted((left, right) => left - right);
  if (sorted.length === 0) return null;
  const index = Math.min(sorted.length - 1, Math.max(0, Math.ceil(sorted.length * fraction) - 1));
  return rounded(sorted[index]);
}

function uniqueLogs(pages: readonly unknown[]): readonly AnalysisLog[] {
  const byRequest = new Map<string, AnalysisLog>();
  for (const page of pages) {
    for (const log of parseLogPage(page).data) {
      if (!byRequest.has(log.request_id)) byRequest.set(log.request_id, log);
    }
  }
  return [...byRequest.values()];
}

function canonicalModel(model: string | null | undefined): string | null {
  if (!model) return null;
  return model.split("/").at(-1)?.toLowerCase() ?? null;
}

function providerSignals(logs: readonly AnalysisLog[]): readonly SpendSignal[] {
  const providersByModel = new Map<string, Set<string>>();
  for (const log of logs) {
    const model = canonicalModel(log.model);
    const provider = log.custom_llm_provider ?? null;
    if (!model || !provider) continue;
    const providers = providersByModel.get(model) ?? new Set<string>();
    providers.add(provider);
    providersByModel.set(model, providers);
  }
  const shared = [...providersByModel.entries()].filter(([, providers]) => providers.size > 1);
  if (shared.length === 0) return [];
  return [
    {
      code: "multiple_providers_for_same_model",
      severity: "info",
      summary:
        "The sampled requests use the same model through multiple providers. Confirm whether this routing is intentional.",
      evidence: {
        models: shared.slice(0, 5).map(([model, providers]) => ({ model, providers: [...providers].toSorted() })),
      },
    },
  ];
}

export function previousPeriod(range: DateRange): DateRange {
  const start = Date.parse(`${range.start_date}T00:00:00Z`);
  const end = Date.parse(`${range.end_date}T00:00:00Z`);
  const days = Math.floor((end - start) / 86_400_000) + 1;
  const previousEnd = new Date(start - 86_400_000);
  const previousStart = new Date(previousEnd.getTime() - (days - 1) * 86_400_000);
  return {
    start_date: previousStart.toISOString().slice(0, 10),
    end_date: previousEnd.toISOString().slice(0, 10),
  };
}

function growthSignals(
  current: UsagePeriodSummary,
  previous: UsagePeriodSummary,
  spendChange: number | null,
): readonly SpendSignal[] {
  if (spendChange == null) {
    if ((current.total_spend_usd ?? 0) <= 0 || previous.total_spend_usd !== 0) return [];
    return [
      {
        code: "new_spend_without_previous_baseline",
        severity: "warning",
        summary:
          "Spend appeared with no recorded spend in the preceding period. Confirm whether this is a new workload or missing data.",
        evidence: { current: current.total_spend_usd, previous: previous.total_spend_usd },
      },
    ];
  }
  if (spendChange < 50) return [];
  const doubled = spendChange >= 100;
  return [
    {
      code: doubled ? "spend_more_than_doubled" : "spend_growth",
      severity: doubled ? "high" : "warning",
      summary: doubled
        ? "Spend more than doubled compared with the preceding period of equal length."
        : "Spend grew by at least half compared with the preceding period.",
      evidence: {
        spend_change_percent: spendChange,
        current: current.total_spend_usd,
        previous: previous.total_spend_usd,
      },
    },
  ];
}

function efficiencySignals(current: UsagePeriodSummary): readonly SpendSignal[] {
  const signals: SpendSignal[] = [];
  const promptHeavy = (current.average_prompt_tokens ?? 0) >= 100_000;
  const outputImbalanced = (current.input_output_ratio ?? 0) >= 50;
  const lowCache =
    current.average_prompt_tokens != null &&
    current.average_prompt_tokens >= 50_000 &&
    current.cache_read_ratio != null &&
    current.cache_read_ratio < 0.1;
  if (promptHeavy) {
    signals.push({
      code: "high_context_usage",
      severity: "warning",
      summary: "Average prompt size is very large. Verify whether full histories are expected to be resent.",
      evidence: { average_prompt_tokens: current.average_prompt_tokens },
    });
  }
  if (outputImbalanced) {
    signals.push({
      code: "high_input_output_ratio",
      severity: "warning",
      summary: "Input tokens greatly exceed output tokens. Check context reuse, caching and retry behavior.",
      evidence: { input_output_ratio: current.input_output_ratio },
    });
  }
  if (lowCache) {
    signals.push({
      code: "low_cache_reuse",
      severity: "info",
      summary: "Large prompts have low recorded cache reuse.",
      evidence: {
        average_prompt_tokens: current.average_prompt_tokens,
        cache_read_ratio: current.cache_read_ratio,
      },
    });
  }
  return signals;
}

function reliabilitySignals(
  current: UsagePeriodSummary,
  invalidModelCount: number,
  largestRequestSpend: number | null,
  largestRequestId: string | undefined,
): readonly SpendSignal[] {
  const signals: SpendSignal[] = [];
  const failuresElevated = (current.failed_requests ?? 0) >= 5 && (current.failure_rate ?? 0) >= 0.1;
  const requestOutlier =
    current.total_requests != null &&
    current.total_requests >= 10 &&
    current.average_cost_per_request_usd != null &&
    largestRequestSpend != null &&
    largestRequestSpend >= current.average_cost_per_request_usd * 5;
  if (failuresElevated) {
    signals.push({
      code: "elevated_failure_rate",
      severity: "warning",
      summary: "A meaningful share of requests failed. Inspect retries and client error handling.",
      evidence: { failed_requests: current.failed_requests, failure_rate: current.failure_rate },
    });
  }
  if (invalidModelCount > 0) {
    signals.push({
      code: "invalid_model_requests",
      severity: "info",
      summary:
        "Requests for unknown-model were recorded. They may have zero cost but indicate invalid client configuration.",
      evidence: { count: invalidModelCount },
    });
  }
  if (requestOutlier) {
    signals.push({
      code: "single_request_cost_outlier",
      severity: "warning",
      summary: "The most expensive sampled request costs at least five times the period average.",
      evidence: {
        request_id: largestRequestId,
        request_spend_usd: rounded(largestRequestSpend, 6),
        average_request_spend_usd: current.average_cost_per_request_usd,
      },
    });
  }
  return signals;
}

function concentrationSignals(topTenShare: number | null, sampleSize: number): readonly SpendSignal[] {
  if (topTenShare == null || topTenShare < 0.5 || sampleSize < 10) return [];
  return [
    {
      code: "spend_concentrated_in_few_requests",
      severity: "warning",
      summary: "The ten most expensive sampled requests account for at least half of period spend.",
      evidence: { share: topTenShare, sampled: sampleSize },
    },
  ];
}

export function analyzeUserSpendAnomalies(input: {
  userId: string;
  period: DateRange;
  comparisonPeriod: DateRange;
  currentUsage: unknown;
  previousUsage: unknown;
  topSpend: unknown;
  topTokens: unknown;
  recentLogs: unknown;
  invalidModelLogs: unknown;
}): UserSpendAnalysis {
  const current = summarizeUsageReport(usageReportSchema.parse(input.currentUsage));
  const previous = summarizeUsageReport(usageReportSchema.parse(input.previousUsage));
  const topSpendLogs = parseLogPage(input.topSpend).data;
  const topTokenLogs = parseLogPage(input.topTokens).data;
  const recent = parseLogPage(input.recentLogs).data;
  const invalidModelPage = parseLogPage(input.invalidModelLogs);
  const invalidModelCount = invalidModelPage.total ?? invalidModelPage.data.length;
  const allSampled = uniqueLogs([input.topSpend, input.topTokens, input.recentLogs]);
  const recentPromptTokens = recent
    .map(({ prompt_tokens }) => prompt_tokens)
    .filter((value): value is number => value != null);
  const recentSpend = recent.map(({ spend }) => spend).filter((value): value is number => value != null);
  const cacheKnown = recent.map(({ cache_hit }) => requestCacheHit(cache_hit)).filter((value) => value != null);
  const cacheHits = cacheKnown.filter(Boolean).length;
  const spendChange = percentChange(current.total_spend_usd, previous.total_spend_usd);
  const requestChange = percentChange(current.total_requests, previous.total_requests);
  const topTenSpend = sumRequired(topSpendLogs.slice(0, 10).map(({ spend }) => spend ?? 0));
  const topTenShare = ratio(topTenSpend, current.total_spend_usd);
  const largestRequestSpend = topSpendLogs[0]?.spend ?? null;

  const signals: readonly SpendSignal[] = [
    ...(current.total_requests === 0
      ? [
          {
            code: "no_recorded_usage",
            severity: "info" as const,
            summary: "No usage was recorded for the selected user and period.",
            evidence: { start_date: input.period.start_date, end_date: input.period.end_date },
          },
        ]
      : []),
    ...growthSignals(current, previous, spendChange),
    ...efficiencySignals(current),
    ...reliabilitySignals(current, Math.trunc(invalidModelCount), largestRequestSpend, topSpendLogs[0]?.request_id),
    ...concentrationSignals(topTenShare, topSpendLogs.length),
    ...providerSignals(allSampled),
  ];

  return {
    user_id: input.userId,
    period: input.period,
    comparison_period: input.comparisonPeriod,
    current,
    previous,
    spend_change_percent: spendChange,
    request_change_percent: requestChange,
    top_spend_requests: topSpendLogs.slice(0, 10).map(toRequestInsight),
    token_heavy_requests: topTokenLogs.slice(0, 10).map(toRequestInsight),
    recent_sample: {
      request_count: recent.length,
      prompt_tokens_p50: percentile(recentPromptTokens, 0.5),
      prompt_tokens_p95: percentile(recentPromptTokens, 0.95),
      prompt_tokens_p99: percentile(recentPromptTokens, 0.99),
      spend_usd_p95: percentile(recentSpend, 0.95),
      cache_hit_rate: cacheKnown.length === 0 ? null : rounded(cacheHits / cacheKnown.length),
    },
    signals,
    limitations: [
      "Analysis uses usage aggregates and request metadata only. Prompts and responses are not included.",
      "Statistical signals are review prompts, not proof of improper business use.",
      "Aggregate totals come from usage reports. Request rankings and distribution percentiles use bounded metadata samples.",
      `Distribution percentiles use the ${recent.length} most recent requests in the selected period.`,
    ],
  };
}

function sessionModels(logs: readonly AnalysisLog[]): readonly string[] {
  return [...new Set(logs.map(({ model }) => model).filter((value): value is string => Boolean(value)))].toSorted();
}

function sessionProviders(logs: readonly AnalysisLog[]): readonly string[] {
  return [
    ...new Set(
      logs.map(({ custom_llm_provider }) => custom_llm_provider).filter((value): value is string => Boolean(value)),
    ),
  ].toSorted();
}

function sessionInsight(log: AnalysisLog): SessionInsight | null {
  if (!log.session_id) return null;
  const requestCount = Math.max(1, log.session_total_count ?? 1);
  const spend = log.session_total_spend ?? log.spend ?? 0;
  const promptTokens = log.session_total_prompt_tokens ?? log.prompt_tokens ?? 0;
  const completionTokens = log.session_total_completion_tokens ?? log.completion_tokens ?? 0;
  const totalTokens = log.session_total_tokens ?? log.total_tokens ?? promptTokens + completionTokens;
  const cacheHits = log.session_cache_hit_count ?? (requestCacheHit(log.cache_hit) ? 1 : 0);
  const cacheHitRate = ratio(cacheHits, requestCount) ?? 0;
  const averagePrompt = ratio(promptTokens, requestCount);
  const inputOutputRatio = ratio(promptTokens, completionTokens);
  const models = log.session_models ?? sessionModels([log]);
  return {
    session_id: log.session_id,
    request_count: requestCount,
    spend_usd: rounded(spend, 6) ?? 0,
    total_tokens: rounded(totalTokens) ?? 0,
    prompt_tokens: rounded(promptTokens) ?? 0,
    completion_tokens: rounded(completionTokens) ?? 0,
    average_prompt_tokens: averagePrompt,
    input_output_ratio: inputOutputRatio,
    cache_hit_count: cacheHits,
    cache_hit_rate: cacheHitRate,
    models,
    representative_provider: log.custom_llm_provider ?? null,
    last_activity_at: log.startTime ?? null,
    flags: sessionFlags({
      requestCount,
      averagePromptTokens: averagePrompt,
      inputOutputRatio,
      cacheHitRate,
      models,
      providers: [],
    }),
  };
}

export function summarizeSessionPortfolio(pages: readonly unknown[], limit = 10): SessionPortfolio {
  const parsedPages = pages.map(parseLogPage);
  const bySession = new Map<string, SessionInsight>();
  for (const page of parsedPages) {
    for (const log of page.data) {
      const insight = sessionInsight(log);
      const sessionKey = `${insight?.session_id ?? ""}:${log.api_key ?? ""}`;
      if (insight && !bySession.has(sessionKey)) bySession.set(sessionKey, insight);
    }
  }
  const totalPages = parsedPages[0]?.total_pages ?? null;
  return {
    sessions_scanned: bySession.size,
    total_sessions_reported: parsedPages[0]?.total ?? null,
    pages_scanned: parsedPages.length,
    results_truncated: totalPages == null ? null : totalPages > parsedPages.length,
    top_sessions: [...bySession.values()]
      .toSorted((left, right) => right.spend_usd - left.spend_usd || right.request_count - left.request_count)
      .slice(0, limit),
  };
}

function timestamp(value: string | null | undefined): number {
  if (!value) return 0;
  const parsed = Date.parse(value);
  return Number.isFinite(parsed) ? parsed : 0;
}

function timelineSelection(logs: readonly AnalysisLog[]): readonly AnalysisLog[] {
  const ranked = logs.toSorted((left, right) => (right.spend ?? 0) - (left.spend ?? 0));
  const selected = new Map<string, AnalysisLog>();
  for (const log of [...logs.slice(0, 5), ...logs.slice(-5), ...ranked.slice(0, 5)]) {
    if (!selected.has(log.request_id)) selected.set(log.request_id, log);
  }
  return [...selected.values()].toSorted((left, right) => timestamp(left.startTime) - timestamp(right.startTime));
}

export function summarizeSessionDetail(
  pages: readonly unknown[],
  requestedSessionId: string,
  scope?: { userId: string; period: DateRange },
  aggregate?: SessionAggregate | null,
): SessionDetail {
  const firstPage = pages[0] == null ? null : parseLogPage(pages[0]);
  const totalPages = firstPage?.total_pages ?? null;
  const resultsTruncated = totalPages == null ? null : totalPages > pages.length;
  const logs = uniqueLogs(pages)
    .filter((log) => log.session_id === requestedSessionId)
    .filter(
      (log) =>
        !scope ||
        (log.user === scope.userId &&
          log.startTime != null &&
          log.startTime.slice(0, 10) >= scope.period.start_date &&
          log.startTime.slice(0, 10) <= scope.period.end_date),
    )
    .toSorted((left, right) => timestamp(left.startTime) - timestamp(right.startTime));
  const metricsComplete = aggregate != null || resultsTruncated === false;
  if (logs.length === 0 && (aggregate?.request_count ?? 0) === 0) {
    return {
      found: false,
      session_id: requestedSessionId,
      pages_scanned: pages.length,
      results_truncated: resultsTruncated,
      requests_scanned: 0,
      metrics_complete: metricsComplete,
      request_count: 0,
      spend_usd: 0,
      total_tokens: 0,
      prompt_tokens: 0,
      completion_tokens: 0,
      average_prompt_tokens: null,
      maximum_prompt_tokens: null,
      input_output_ratio: null,
      cache_hit_count: 0,
      cache_hit_rate: 0,
      failure_count: 0,
      failure_rate: 0,
      start_time: null,
      end_time: null,
      models: [],
      providers: [],
      flags: [],
      top_requests: [],
      timeline_sample: [],
    };
  }
  const sampledSpend = sumRequired(logs.map(({ spend }) => spend ?? 0));
  const sampledPromptTokens = sumRequired(logs.map(({ prompt_tokens }) => prompt_tokens ?? 0));
  const sampledCompletionTokens = sumRequired(logs.map(({ completion_tokens }) => completion_tokens ?? 0));
  const sampledTotalTokens = sumRequired(
    logs.map((log) => log.total_tokens ?? (log.prompt_tokens ?? 0) + (log.completion_tokens ?? 0)),
  );
  const promptValues = logs.map(({ prompt_tokens }) => prompt_tokens).filter((value): value is number => value != null);
  const cacheValues = logs.map(({ cache_hit }) => requestCacheHit(cache_hit)).filter((value) => value != null);
  const requestCount = aggregate?.request_count ?? logs.length;
  const spend = aggregate?.spend_usd ?? sampledSpend;
  const promptTokens = aggregate?.prompt_tokens ?? sampledPromptTokens;
  const completionTokens = aggregate?.completion_tokens ?? sampledCompletionTokens;
  const totalTokens = aggregate?.total_tokens ?? sampledTotalTokens;
  const cacheHits = aggregate?.cache_hit_count ?? cacheValues.filter(Boolean).length;
  const failureCount = aggregate?.failure_count ?? logs.filter(isFailure).length;
  const models = aggregate?.models?.toSorted() ?? sessionModels(logs);
  const providers = aggregate?.providers?.toSorted() ?? sessionProviders(logs);
  const window = Math.max(1, Math.floor(requestCount / 3));
  const earlyPrompt = logs
    .slice(0, window)
    .map(({ prompt_tokens }) => prompt_tokens)
    .filter((value): value is number => value != null);
  const latePrompt = logs
    .slice(-window)
    .map(({ prompt_tokens }) => prompt_tokens)
    .filter((value): value is number => value != null);
  const earlyAverage = sumKnown(earlyPrompt);
  const lateAverage = sumKnown(latePrompt);
  const growthRatio =
    resultsTruncated === false && requestCount >= 6 && earlyAverage != null && lateAverage != null && earlyAverage > 0
      ? lateAverage / earlyAverage
      : null;
  const averagePrompt = ratio(promptTokens, requestCount);
  const inputOutputRatio = ratio(promptTokens, completionTokens);
  const cacheHitRate = aggregate ? ratio(cacheHits, requestCount) ?? 0 : ratio(cacheHits, cacheValues.length) ?? 0;
  const failureRate = failureCount / requestCount;

  return {
    found: true,
    session_id: requestedSessionId,
    pages_scanned: pages.length,
    results_truncated: resultsTruncated,
    requests_scanned: logs.length,
    metrics_complete: metricsComplete,
    request_count: requestCount,
    spend_usd: rounded(spend, 6) ?? 0,
    total_tokens: rounded(totalTokens) ?? 0,
    prompt_tokens: rounded(promptTokens) ?? 0,
    completion_tokens: rounded(completionTokens) ?? 0,
    average_prompt_tokens: averagePrompt,
    maximum_prompt_tokens: resultsTruncated || promptValues.length === 0 ? null : rounded(Math.max(...promptValues)),
    input_output_ratio: inputOutputRatio,
    cache_hit_count: cacheHits,
    cache_hit_rate: rounded(cacheHitRate) ?? 0,
    failure_count: failureCount,
    failure_rate: rounded(failureRate) ?? 0,
    start_time: aggregate?.start_time ?? logs[0]?.startTime ?? null,
    end_time: aggregate?.end_time ?? logs.at(-1)?.endTime ?? logs.at(-1)?.startTime ?? null,
    models,
    providers,
    flags: sessionFlags({
      requestCount,
      averagePromptTokens: averagePrompt,
      inputOutputRatio,
      cacheHitRate,
      failureCount,
      failureRate,
      models,
      providers,
      contextGrowthRatio: growthRatio,
    }),
    top_requests: logs
      .toSorted((left, right) => (right.spend ?? 0) - (left.spend ?? 0))
      .slice(0, 10)
      .map(toRequestInsight),
    timeline_sample: timelineSelection(logs).slice(0, 15).map(toRequestInsight),
  };
}
