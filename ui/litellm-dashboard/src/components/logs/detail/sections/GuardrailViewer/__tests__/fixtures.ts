export interface GuardrailInformation {
  duration: number | null;
  end_time: number | null;
  start_time: number | null;
  guardrail_mode: string | string[] | Record<string, unknown> | null;
  guardrail_name: string;
  guardrail_status: string;
  guardrail_response: unknown;
  masked_entity_count: Record<string, number>;
  guardrail_usage?: Record<string, number>;
  guardrail_cost?: number;
  guardrail_cost_in_spend?: boolean;
  guardrail_provider?: string;
}

// ===== Builders =====
export const makeMaskedCounts = (overrides: Record<string, number> = {}) => ({
  EMAIL_ADDRESS: 2,
  PHONE_NUMBER: 1,
  ...overrides,
});

export const makeGuardrailInformation = (overrides: Partial<GuardrailInformation> = {}): GuardrailInformation => ({
  guardrail_name: "pii-rail",
  guardrail_mode: "post",
  guardrail_status: "success",
  start_time: 1_700_000_000,
  end_time: 1_700_000_123,
  duration: 0.123456,
  guardrail_response: {},
  masked_entity_count: makeMaskedCounts(),
  ...overrides,
});
