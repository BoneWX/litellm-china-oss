import type { ExportColumn } from "./types";

export const EXPORT_COLUMN_OPTIONS: readonly { value: ExportColumn; label: string }[] = [
  { value: "date", label: "Date" },
  { value: "entity_id", label: "Team ID" },
  { value: "entity_alias", label: "Team" },
  { value: "api_key", label: "API Key" },
  { value: "key_alias", label: "Key Alias" },
  { value: "user_id", label: "User ID" },
  { value: "user_email", label: "User Email" },
  { value: "model", label: "Model" },
  { value: "spend", label: "Spend (CNY)" },
  { value: "flat_cost", label: "Flat Cost (CNY)" },
  { value: "prompt_tokens", label: "Prompt Tokens" },
  { value: "completion_tokens", label: "Completion Tokens" },
  { value: "total_tokens", label: "Total Tokens" },
  { value: "api_requests", label: "Requests" },
  { value: "successful_requests", label: "Successful Requests" },
  { value: "failed_requests", label: "Failed Requests" },
  { value: "cache_read_input_tokens", label: "Cache Read Tokens" },
  { value: "cache_creation_input_tokens", label: "Cache Creation Tokens" },
];

export const FULL_DETAIL_COLUMNS: readonly ExportColumn[] = EXPORT_COLUMN_OPTIONS.map(({ value }) => value);

export const FINANCE_DEFAULT_COLUMNS: readonly ExportColumn[] = ["date", "entity_alias", "model", "spend"];
