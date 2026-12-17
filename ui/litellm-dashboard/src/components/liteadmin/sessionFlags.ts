export type SessionFlagSeverity = "info" | "warning" | "high";

export interface SessionFlag {
  code: string;
  severity: SessionFlagSeverity;
  summary: string;
  evidence: Readonly<Record<string, unknown>>;
}

export function sessionFlags(input: {
  requestCount: number;
  averagePromptTokens: number | null;
  inputOutputRatio: number | null;
  cacheHitRate: number;
  failureCount?: number;
  failureRate?: number;
  models: readonly string[];
  providers: readonly string[];
  contextGrowthRatio?: number | null;
}): readonly SessionFlag[] {
  const flags: SessionFlag[] = [];
  if ((input.averagePromptTokens ?? 0) >= 100_000) {
    flags.push({
      code: "high_context_usage",
      severity: "warning",
      summary: "This session uses very large prompts on average.",
      evidence: { average_prompt_tokens: input.averagePromptTokens },
    });
  }
  if ((input.inputOutputRatio ?? 0) >= 50) {
    flags.push({
      code: "high_input_output_ratio",
      severity: "warning",
      summary: "This session sends far more input than it receives in output.",
      evidence: { input_output_ratio: input.inputOutputRatio },
    });
  }
  if (input.requestCount >= 5 && (input.averagePromptTokens ?? 0) >= 50_000 && input.cacheHitRate < 0.1) {
    flags.push({
      code: "low_cache_reuse",
      severity: "info",
      summary: "Large prompts in this session have low cache reuse.",
      evidence: { cache_hit_rate: input.cacheHitRate },
    });
  }
  if ((input.failureCount ?? 0) >= 3 && (input.failureRate ?? 0) >= 0.2) {
    flags.push({
      code: "elevated_failure_rate",
      severity: "warning",
      summary: "This session contains repeated failed requests.",
      evidence: { failure_count: input.failureCount, failure_rate: input.failureRate },
    });
  }
  if ((input.contextGrowthRatio ?? 0) >= 2) {
    flags.push({
      code: "context_growth",
      severity: "warning",
      summary: "Prompt size grew substantially during this session.",
      evidence: { late_to_early_prompt_ratio: input.contextGrowthRatio },
    });
  }
  if (input.models.length > 1) {
    flags.push({
      code: "model_switching",
      severity: "info",
      summary: "This session used multiple models.",
      evidence: { models: input.models.slice(0, 10) },
    });
  }
  if (input.providers.length > 1) {
    flags.push({
      code: "provider_switching",
      severity: "info",
      summary: "This session used multiple providers.",
      evidence: { providers: input.providers.slice(0, 10) },
    });
  }
  return flags;
}
