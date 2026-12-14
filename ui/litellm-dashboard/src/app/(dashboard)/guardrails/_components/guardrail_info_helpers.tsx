import type { ParseKeys, TFunction } from "i18next";
import i18n from "@/i18n/i18n";
import litellmLogo from "../../../../../public/assets/logos/litellm_monogram.svg";

export enum GuardrailProviders {
  LitellmContentFilter = "LiteLLM Content Filter",
  ToolPermission = "Tool Permission Guardrail",
  BlockCodeExecution = "Block Code Execution",
  CodeAudit = "Code Audit",
  SecretRedaction = "Secret Redaction",
  LlmAsAJudge = "LiteLLM LLM as a Judge",
  GenericGuardrailApi = "Generic Guardrail API",
}

export const PRODUCT_GUARDRAIL_PROVIDER_KEYS = new Set([
  "block_code_execution",
  "code_audit",
  "custom_code",
  "generic_guardrail_api",
  "hide-secrets",
  "litellm_content_filter",
  "llm_as_a_judge",
  "mcp_end_user_permission",
  "mcp_jwt_signer",
  "mcp_security",
  "secret_redaction",
  "tool_permission",
  "tool_policy",
  "unified_guardrail",
]);

const isProductGuardrailProvider = (providerKey: string) =>
  PRODUCT_GUARDRAIL_PROVIDER_KEYS.has(providerKey) || providerKey.includes(".");

const hasProviderConfig = (
  providerKey: string,
  value: unknown,
): value is Record<string, unknown> & { ui_friendly_name: string } => {
  if (!isProductGuardrailProvider(providerKey) || value === null || typeof value !== "object") {
    return false;
  }
  return "ui_friendly_name" in value && typeof value.ui_friendly_name === "string";
};

// Dynamic guardrail providers object - populated from API response
export let DynamicGuardrailProviders: Record<string, string> = {};

const rawGuardrailProviders = (): Record<string, string> =>
  Object.keys(DynamicGuardrailProviders).length > 0
    ? DynamicGuardrailProviders
    : Object.fromEntries(Object.entries(GuardrailProviders));

const providerNameKey = (providerValue: string): ParseKeys =>
  `guardrails.providerNames.${providerValue}` as ParseKeys;

// Function to populate dynamic providers from API response
export const populateGuardrailProviders = (providerParamsResponse: Record<string, unknown>) => {
  const providers: Record<string, string> = { ...GuardrailProviders };

  // Add dynamic providers from API response
  Object.entries(providerParamsResponse).forEach(([key, value]) => {
    if (hasProviderConfig(key, value)) {
      // Create a key from the provider name (camelCase)
      const providerKey = key
        .split("_")
        .map((word, index) =>
          index === 0 ? word.charAt(0).toUpperCase() + word.slice(1) : word.charAt(0).toUpperCase() + word.slice(1),
        )
        .join("");

      providers[providerKey] = value.ui_friendly_name;
    }
  });

  DynamicGuardrailProviders = providers;
  return providers;
};

export const getGuardrailProviderDisplayName = (
  providerKey: string,
  t: TFunction = i18n.t.bind(i18n),
): string => {
  const rawName = rawGuardrailProviders()[providerKey] ?? providerKey;
  const providerValue = guardrail_provider_map[providerKey];
  return providerValue ? t(providerNameKey(providerValue), { defaultValue: rawName }) : rawName;
};

// Function to get current guardrail providers (dynamic or fallback to legacy)
export const getGuardrailProviders = () =>
  Object.fromEntries(Object.keys(rawGuardrailProviders()).map((key) => [key, getGuardrailProviderDisplayName(key)]));

export const guardrail_provider_map: Record<string, string> = {
  LitellmContentFilter: "litellm_content_filter",
  ToolPermission: "tool_permission",
  BlockCodeExecution: "block_code_execution",
  CodeAudit: "code_audit",
  SecretRedaction: "secret_redaction",
  LlmAsAJudge: "llm_as_a_judge",
  GenericGuardrailApi: "generic_guardrail_api",
};

// Search aliases matched alongside the provider label in the add-guardrail provider combobox
export const guardrail_provider_search_aliases: Record<string, string[]> = {};

// Function to populate provider map from API response - updates the original map
export const populateGuardrailProviderMap = (providerParamsResponse: Record<string, unknown>) => {
  // Add dynamic providers from API response directly to the main map
  Object.entries(providerParamsResponse).forEach(([key, value]) => {
    if (hasProviderConfig(key, value)) {
      // Create a key from the provider name (camelCase)
      const providerKey = key
        .split("_")
        .map((word, index) =>
          index === 0 ? word.charAt(0).toUpperCase() + word.slice(1) : word.charAt(0).toUpperCase() + word.slice(1),
        )
        .join("");

      guardrail_provider_map[providerKey] = key; // Add directly to the main map
    }
  });
};

// Normalizes a form "mode" value (string, string[], or empty) into a string array
export const toModeArray = (raw: unknown): string[] => {
  if (Array.isArray(raw)) return raw.filter((m): m is string => typeof m === "string");
  if (typeof raw === "string") return [raw];
  return [];
};

export type LoggingOnlyScope = "input" | "output";
export type LoggingOnlyScopeChoice = "default" | LoggingOnlyScope;
export type LoggingOnlyScopeOption = { label: string; value: LoggingOnlyScopeChoice };

export const normalizeLoggingOnlyScopeChoice = (
  choice: LoggingOnlyScopeChoice,
  directionalScopeSupported: boolean,
): LoggingOnlyScopeChoice => (directionalScopeSupported || choice === "default" ? choice : "default");

const LOGGING_ONLY_SCOPE_OPTIONS: { labelKey: ParseKeys; value: LoggingOnlyScopeChoice }[] = [
  { labelKey: "guardrails.modeOptions.loggingOnlyScope.default", value: "default" },
  { labelKey: "guardrails.modeOptions.loggingOnlyScope.input", value: "input" },
  { labelKey: "guardrails.modeOptions.loggingOnlyScope.output", value: "output" },
];

export const loggingOnlyScopeToChoice = (v: string | null | undefined): LoggingOnlyScopeChoice =>
  v === "input" || v === "output" ? v : "default";

export const choiceToLoggingOnlyScope = (choice: LoggingOnlyScopeChoice | undefined): LoggingOnlyScope | null =>
  choice === "input" || choice === "output" ? choice : null;

export const loggingOnlyContinueFromParams = (
  litellmParams:
    | {
        logging_only_scope?: string | null;
        logging_only_continue_on_input_failure?: boolean | null;
      }
    | null
    | undefined,
): boolean =>
  litellmParams?.logging_only_continue_on_input_failure === true &&
  (litellmParams?.logging_only_scope === null || litellmParams?.logging_only_scope === undefined);

export const effectiveLoggingOnlyContinue = (
  choice: LoggingOnlyScopeChoice | undefined,
  toggle: boolean | undefined,
): boolean => choice === "default" && toggle === true;

export const getLoggingOnlyScopeUpdate = (
  litellmParams:
    | {
        logging_only_scope?: string | null;
        logging_only_continue_on_input_failure?: boolean | null;
      }
    | null
    | undefined,
  choice: LoggingOnlyScopeChoice | undefined,
  continueToggle: boolean | undefined,
): { logging_only_scope?: LoggingOnlyScope | null; logging_only_continue_on_input_failure?: boolean } => {
  if (
    choice === undefined ||
    (choice === loggingOnlyScopeToChoice(litellmParams?.logging_only_scope) &&
      effectiveLoggingOnlyContinue(choice, continueToggle) === loggingOnlyContinueFromParams(litellmParams))
  )
    return {};
  return {
    logging_only_scope: choiceToLoggingOnlyScope(choice),
    logging_only_continue_on_input_failure: effectiveLoggingOnlyContinue(choice, continueToggle),
  };
};

export const formatLoggingOnlyScope = (v: string | null | undefined, t: TFunction = i18n.t.bind(i18n)): string => {
  if (v === "input") return t("guardrails.modeOptions.loggingOnlyScope.input");
  if (v === "output") return t("guardrails.modeOptions.loggingOnlyScope.output");
  return t("guardrails.modeOptions.loggingOnlyScope.default");
};

export const modeIncludesLoggingOnly = (raw: unknown): boolean => {
  if (toModeArray(raw).includes("logging_only")) return true;
  if (raw === null || typeof raw !== "object") return false;

  const { tags, default: fallback } = raw as { tags?: Record<string, unknown>; default?: unknown };
  const taggedModes =
    tags && typeof tags === "object"
      ? Object.values(tags).some((mode) => toModeArray(mode).includes("logging_only"))
      : false;
  return toModeArray(fallback).includes("logging_only") || taggedModes;
};

export const getLoggingOnlyScopeOptions = (
  directionalScopeSupported: boolean,
  t: TFunction = i18n.t.bind(i18n),
): LoggingOnlyScopeOption[] =>
  LOGGING_ONLY_SCOPE_OPTIONS.filter((option) => directionalScopeSupported || option.value === "default").map(
    ({ labelKey, value }) => ({ label: t(labelKey), value }),
  );

export const supportsDirectionalLoggingOnlyScope = (
  settings: { providers_without_directional_logging_only_scope?: string[] } | null,
  selectedProvider: string | null,
): boolean => {
  const providerKey = selectedProvider
    ? (
        guardrail_provider_map[selectedProvider] ??
        Object.values(guardrail_provider_map).find((value) => value.toLowerCase() === selectedProvider.toLowerCase())
      )?.toLowerCase()
    : null;
  return !providerKey || !settings?.providers_without_directional_logging_only_scope?.includes(providerKey);
};

export const formatGuardrailMode = (raw: unknown): string => {
  const flat: string[] = toModeArray(raw);
  if (flat.length > 0) return flat.join(", ");
  if (raw === null || typeof raw !== "object") return "";

  const { tags, default: fallback } = raw as { tags?: Record<string, unknown>; default?: unknown };
  const tagged: string[] = tags && typeof tags === "object" ? Object.values(tags).flatMap(toModeArray) : [];
  const modes: string[] = Array.from(new Set([...toModeArray(fallback), ...tagged]));
  return modes.length > 0 ? `${modes.join(", ")} (tag-based)` : "";
};

// Resolves the supported modes for the selected provider, falling back to the global list
export const getSupportedModesForProvider = (
  settings: { supported_modes?: string[]; supported_modes_by_provider?: Record<string, string[]> } | null,
  selectedProvider: string | null,
): string[] | undefined => {
  const providerKey = selectedProvider ? guardrail_provider_map[selectedProvider]?.toLowerCase() : null;
  const perProvider =
    providerKey && settings?.supported_modes_by_provider
      ? settings.supported_modes_by_provider[providerKey]
      : undefined;
  return perProvider ?? settings?.supported_modes;
};

// Decides if we should render the Content Filter config settings for a given provider
export const shouldRenderContentFilterConfigSettings = (provider: string | null) => {
  if (!provider) {
    return false;
  }
  return guardrail_provider_map[provider]?.toLowerCase() === "litellm_content_filter";
};

export const shouldRenderLLMJudgeFields = (provider: string | null) => {
  if (!provider) return false;
  return guardrail_provider_map[provider] === "llm_as_a_judge";
};

export const guardrailLogoMap = {
  "LiteLLM Content Filter": litellmLogo.src,
  "LiteLLM LLM as a Judge": litellmLogo.src,
  "Hide Secrets": litellmLogo.src,
  "Generic Guardrail API": litellmLogo.src,
} satisfies Record<string, string>;

export const getGuardrailLogo = (displayName: string): string | undefined =>
  Object.prototype.hasOwnProperty.call(guardrailLogoMap, displayName)
    ? guardrailLogoMap[displayName as keyof typeof guardrailLogoMap]
    : undefined;

export const getGuardrailLogoAndName = (guardrailValue: string): { logo: string; displayName: string } => {
  if (!guardrailValue) {
    return { logo: "", displayName: "-" };
  }

  // Find the enum key by matching guardrail_provider_map values
  const enumKey = Object.keys(guardrail_provider_map).find(
    (key) => guardrail_provider_map[key].toLowerCase() === guardrailValue.toLowerCase(),
  );

  if (!enumKey) {
    return { logo: "", displayName: guardrailValue };
  }

  const rawDisplayName = rawGuardrailProviders()[enumKey] ?? guardrailValue;
  const displayName = getGuardrailProviderDisplayName(enumKey);
  const logo = getGuardrailLogo(rawDisplayName) ?? "";

  return { logo, displayName: displayName || guardrailValue };
};

/** Tri-state UI value for `litellm_params.skip_system_message_in_guardrail` (inherit = use global). */
export type SkipSystemMessageChoice = "inherit" | "yes" | "no";

export function skipSystemMessageToChoice(v: boolean | null | undefined): SkipSystemMessageChoice {
  if (v === true) return "yes";
  if (v === false) return "no";
  return "inherit";
}

/** Create flow: omit key when inheriting global default. */
export function choiceToSkipSystemForCreate(choice: SkipSystemMessageChoice | undefined): boolean | undefined {
  if (choice === "yes") return true;
  if (choice === "no") return false;
  return undefined;
}

/** Tri-state UI value for `litellm_params.skip_tool_message_in_guardrail` (inherit = use global). */
export type SkipToolMessageChoice = "inherit" | "yes" | "no";

export function skipToolMessageToChoice(v: boolean | null | undefined): SkipToolMessageChoice {
  if (v === true) return "yes";
  if (v === false) return "no";
  return "inherit";
}

/** Create flow: omit key when inheriting global default. */
export function choiceToSkipToolForCreate(choice: SkipToolMessageChoice | undefined): boolean | undefined {
  if (choice === "yes") return true;
  if (choice === "no") return false;
  return undefined;
}

export const GUARDRAIL_STREAM_SCOPES = ["both", "streaming", "non_streaming"] as const;
export type GuardrailStreamScope = (typeof GUARDRAIL_STREAM_SCOPES)[number];

export const STREAM_SCOPE_OPTIONS: { value: GuardrailStreamScope; labelKey: ParseKeys }[] = [
  { value: "both", labelKey: "guardrails.modeOptions.streamScope.both" },
  { value: "streaming", labelKey: "guardrails.modeOptions.streamScope.streaming" },
  { value: "non_streaming", labelKey: "guardrails.modeOptions.streamScope.nonStreaming" },
];

export const isGuardrailStreamScope = (value: unknown): value is GuardrailStreamScope =>
  value === "both" || value === "streaming" || value === "non_streaming";

export const streamScopeForMode = (raw: unknown, mode: string): GuardrailStreamScope => {
  if (isGuardrailStreamScope(raw)) return raw;
  if (raw !== null && typeof raw === "object" && !Array.isArray(raw)) {
    const value = (raw as Record<string, unknown>)[mode];
    if (isGuardrailStreamScope(value)) return value;
  }
  return "both";
};

export const streamScopeByModeFromConfig = (raw: unknown, modes: string[]): Record<string, GuardrailStreamScope> =>
  Object.fromEntries(modes.map((mode) => [mode, streamScopeForMode(raw, mode)]));

export const streamScopePayload = (
  modes: string[],
  scopes: Record<string, GuardrailStreamScope>,
): GuardrailStreamScope | Record<string, GuardrailStreamScope> | undefined => {
  const perMode: Record<string, GuardrailStreamScope> = Object.fromEntries(
    modes.map((mode) => [mode, scopes[mode] ?? "both"]),
  );
  const values = Object.values(perMode);
  if (values.length === 0 || values.every((scope) => scope === "both")) return undefined;
  const unique = new Set(values);
  if (unique.size === 1) return values[0];
  return Object.fromEntries(Object.entries(perMode).filter((entry) => entry[1] !== "both"));
};

export const formatGuardrailStreamScope = (raw: unknown, t: TFunction = i18n.t.bind(i18n)): string => {
  if (isGuardrailStreamScope(raw)) {
    const option = STREAM_SCOPE_OPTIONS.find((candidate) => candidate.value === raw);
    return option ? t(option.labelKey) : raw;
  }
  if (raw !== null && typeof raw === "object" && !Array.isArray(raw)) {
    const entries = Object.entries(raw as Record<string, unknown>).filter(
      (entry): entry is [string, GuardrailStreamScope] => isGuardrailStreamScope(entry[1]),
    );
    if (entries.length === 0) return "";
    return entries.map(([mode, scope]) => `${mode}: ${formatGuardrailStreamScope(scope, t)}`).join(", ");
  }
  return "";
};

export const streamScopeForUpdate = (
  modes: string[],
  nextByMode: Record<string, GuardrailStreamScope>,
  previousRaw: unknown,
  previousModes: string[] = modes,
): GuardrailStreamScope | Record<string, GuardrailStreamScope> | undefined => {
  const previousMap: Record<string, unknown> =
    previousRaw !== null && typeof previousRaw === "object" && !Array.isArray(previousRaw)
      ? (previousRaw as Record<string, unknown>)
      : {};
  const preserved: Record<string, GuardrailStreamScope> = Object.fromEntries(
    Object.entries(previousMap).filter(
      (entry): entry is [string, GuardrailStreamScope] => !modes.includes(entry[0]) && isGuardrailStreamScope(entry[1]),
    ),
  );
  const nextModes = [...modes, ...Object.keys(preserved)];
  const nextStreamScope = streamScopePayload(nextModes, {
    ...preserved,
    ...Object.fromEntries(modes.map((mode) => [mode, nextByMode[mode] ?? "both"])),
  });
  const previousCompareModes = Object.keys(previousMap).length > 0 ? Object.keys(previousMap) : previousModes;
  const previousStreamScope = streamScopePayload(
    previousCompareModes,
    streamScopeByModeFromConfig(previousRaw, previousCompareModes),
  );
  if (JSON.stringify(nextStreamScope ?? "both") === JSON.stringify(previousStreamScope ?? "both")) {
    return undefined;
  }
  return nextStreamScope ?? "both";
};
