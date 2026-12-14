import { describe, expect, it, beforeEach } from "vitest";
import i18n from "@/i18n/i18n";
import {
  populateGuardrailProviders,
  populateGuardrailProviderMap,
  getGuardrailProviders,
  shouldRenderContentFilterConfigSettings,
  getGuardrailLogoAndName,
  getGuardrailProviderDisplayName,
  DynamicGuardrailProviders,
  guardrail_provider_map,
  GuardrailProviders,
  skipSystemMessageToChoice,
  choiceToSkipSystemForCreate,
  skipToolMessageToChoice,
  choiceToSkipToolForCreate,
  formatGuardrailMode,
  formatGuardrailStreamScope,
  streamScopeByModeFromConfig,
  streamScopeForMode,
  streamScopeForUpdate,
  streamScopePayload,
  loggingOnlyScopeToChoice,
  choiceToLoggingOnlyScope,
  loggingOnlyContinueFromParams,
  getLoggingOnlyScopeUpdate,
  getLoggingOnlyScopeOptions,
  formatLoggingOnlyScope,
  modeIncludesLoggingOnly,
  normalizeLoggingOnlyScopeChoice,
  supportsDirectionalLoggingOnlyScope,
} from "./guardrail_info_helpers";

describe("guardrail_info_helpers", () => {
  // Reset mutable module state between tests
  beforeEach(() => {
    // Clear DynamicGuardrailProviders by repopulating with empty
    Object.keys(DynamicGuardrailProviders).forEach((key) => delete DynamicGuardrailProviders[key]);
    // Remove any dynamically added keys from guardrail_provider_map
    const staticKeys = new Set([
      "LitellmContentFilter",
      "ToolPermission",
      "BlockCodeExecution",
      "CodeAudit",
      "SecretRedaction",
      "LlmAsAJudge",
      "GenericGuardrailApi",
    ]);
    Object.keys(guardrail_provider_map).forEach((key) => {
      if (!staticKeys.has(key)) delete guardrail_provider_map[key];
    });
  });

  describe("populateGuardrailProviders", () => {
    it("should keep product providers and reject partner providers from the API response", () => {
      const apiResponse = {
        llm_as_a_judge: {
          ui_friendly_name: "LiteLLM LLM as a Judge",
          some_param: { required: true },
        },
        zscaler_ai_guard: {
          ui_friendly_name: "Zscaler AI Guard",
          some_param: { required: true },
        },
        aporia_ai: {
          ui_friendly_name: "Aporia AI",
        },
      };

      const result = populateGuardrailProviders(apiResponse);

      expect(result.LlmAsAJudge).toBe("LiteLLM LLM as a Judge");
      expect(result.PresidioPII).toBeUndefined();
      expect(result.Bedrock).toBeUndefined();
      expect(result.Lakera).toBeUndefined();
      expect(result.ZscalerAiGuard).toBeUndefined();
      expect(result.AporiaAi).toBeUndefined();
      expect(DynamicGuardrailProviders).toEqual(result);
    });

    it("should skip entries without ui_friendly_name", () => {
      const apiResponse = {
        llm_as_a_judge: { ui_friendly_name: "LiteLLM LLM as a Judge" },
        invalid_provider: { some_field: "no ui_friendly_name" },
        string_value: "not an object",
      };

      const result = populateGuardrailProviders(apiResponse);

      expect(result.LlmAsAJudge).toBe("LiteLLM LLM as a Judge");
      expect(result.InvalidProvider).toBeUndefined();
      expect(result.StringValue).toBeUndefined();
    });
  });

  describe("getGuardrailProviders", () => {
    it("should return product GuardrailProviders when no dynamic providers are populated", () => {
      const result = getGuardrailProviders();

      expect(result).toEqual(GuardrailProviders);
      expect(result).toHaveProperty("LlmAsAJudge", "LiteLLM LLM as a Judge");
      expect(result).not.toHaveProperty("PresidioPII");
    });

    it("should return dynamic providers when populated", () => {
      populateGuardrailProviders({
        block_code_execution: { ui_friendly_name: "Block Code Execution" },
      });

      const result = getGuardrailProviders();

      expect(result.BlockCodeExecution).toBe("Block Code Execution");
      expect(result.LlmAsAJudge).toBe("LiteLLM LLM as a Judge");
      expect(result.PresidioPII).toBeUndefined();
    });
  });

  describe("shouldRenderContentFilterConfigSettings", () => {
    it("should return true when dynamic providers include LiteLLM Content Filter", () => {
      populateGuardrailProviders({
        litellm_content_filter: {
          ui_friendly_name: "LiteLLM Content Filter",
        },
      });

      expect(shouldRenderContentFilterConfigSettings("LitellmContentFilter")).toBe(true);
    });

    it("should return false for unrelated providers", () => {
      expect(shouldRenderContentFilterConfigSettings("PresidioPII")).toBe(false);
    });

    it("should return false for null", () => {
      expect(shouldRenderContentFilterConfigSettings(null)).toBe(false);
    });
  });

  describe("getGuardrailLogoAndName", () => {
    it("shows Chinese and English provider names together in the Chinese locale", async () => {
      await i18n.changeLanguage("zh-CN");
      try {
        expect(getGuardrailProviderDisplayName("CodeAudit")).toBe("代码审计（Code Audit）");
        expect(getGuardrailProviders().CodeAudit).toBe("代码审计（Code Audit）");
        expect(getGuardrailLogoAndName("code_audit").displayName).toBe("代码审计（Code Audit）");
      } finally {
        await i18n.changeLanguage("en");
      }
    });

    it("should return correct logo and display name for a known provider value", () => {
      const result = getGuardrailLogoAndName("llm_as_a_judge");

      expect(result.displayName).toBe("LiteLLM LLM as a Judge");
      expect(result.logo).toContain("litellm_monogram.svg");
    });

    it("should return the raw value as displayName when provider is unknown", () => {
      const result = getGuardrailLogoAndName("unknown_provider");

      expect(result.displayName).toBe("unknown_provider");
      expect(result.logo).toBe("");
    });

    it("should return fallback for empty string", () => {
      const result = getGuardrailLogoAndName("");

      expect(result.displayName).toBe("-");
      expect(result.logo).toBe("");
    });

    it("should handle case-insensitive matching of provider values", () => {
      const lower = getGuardrailLogoAndName("llm_as_a_judge");
      const upper = getGuardrailLogoAndName("LLM_AS_A_JUDGE");
      const mixed = getGuardrailLogoAndName("Llm_As_A_Judge");

      expect(lower.displayName).toBe("LiteLLM LLM as a Judge");
      expect(upper.displayName).toBe("LiteLLM LLM as a Judge");
      expect(mixed.displayName).toBe("LiteLLM LLM as a Judge");
    });

    it("should work with dynamically populated product providers", () => {
      populateGuardrailProviders({
        block_code_execution: { ui_friendly_name: "Block Code Execution" },
      });
      populateGuardrailProviderMap({
        block_code_execution: { ui_friendly_name: "Block Code Execution" },
      });

      const result = getGuardrailLogoAndName("block_code_execution");

      expect(result.displayName).toBe("Block Code Execution");
      expect(result.logo).toBe("");
    });

    it("should ignore disabled partner providers from dynamic responses", () => {
      populateGuardrailProviders({
        repelloai: { ui_friendly_name: "RepelloAI Argus" },
      });
      populateGuardrailProviderMap({
        repelloai: { ui_friendly_name: "RepelloAI Argus" },
      });

      const result = getGuardrailLogoAndName("repelloai");

      expect(result.displayName).toBe("repelloai");
      expect(result.logo).toBe("");
    });
  });

  describe("formatGuardrailMode", () => {
    it("renders a single mode and a list of modes", () => {
      expect(formatGuardrailMode("pre_call")).toBe("pre_call");
      expect(formatGuardrailMode(["pre_call", "post_call"])).toBe("pre_call, post_call");
    });

    it("flattens a tag-based mode object into deduped modes instead of returning it verbatim", () => {
      const mode = {
        tags: { "Service-Type: internal-service": "post_call", "Service-Type: batch": ["during_call", "post_call"] },
        default: ["pre_call", "post_call"],
      };

      expect(formatGuardrailMode(mode)).toBe("pre_call, post_call, during_call (tag-based)");
    });

    it("handles a tag-based mode with no default and with no tags", () => {
      expect(formatGuardrailMode({ tags: { "team: a": "post_call" } })).toBe("post_call (tag-based)");
      expect(formatGuardrailMode({ default: "pre_call" })).toBe("pre_call (tag-based)");
    });

    it("returns an empty string for missing or unusable modes", () => {
      expect(formatGuardrailMode(undefined)).toBe("");
      expect(formatGuardrailMode(null)).toBe("");
      expect(formatGuardrailMode({})).toBe("");
      expect(formatGuardrailMode({ tags: {}, default: null })).toBe("");
    });
  });

  describe("logging-only scope helpers", () => {
    it("normalizes directional choices only when the provider does not support them", () => {
      expect(normalizeLoggingOnlyScopeChoice("input", false)).toBe("default");
      expect(normalizeLoggingOnlyScopeChoice("output", false)).toBe("default");
      expect(normalizeLoggingOnlyScopeChoice("default", false)).toBe("default");
      expect(normalizeLoggingOnlyScopeChoice("input", true)).toBe("input");
      expect(normalizeLoggingOnlyScopeChoice("output", true)).toBe("output");
    });

    it("maps API scope values to choices and back", () => {
      expect(loggingOnlyScopeToChoice("input")).toBe("input");
      expect(loggingOnlyScopeToChoice("output")).toBe("output");
      expect(loggingOnlyScopeToChoice(undefined)).toBe("default");
      expect(loggingOnlyScopeToChoice(null)).toBe("default");
      expect(loggingOnlyScopeToChoice("invalid")).toBe("default");

      expect(choiceToLoggingOnlyScope("default")).toBeNull();
      expect(choiceToLoggingOnlyScope(undefined)).toBeNull();
      expect(choiceToLoggingOnlyScope("input")).toBe("input");
      expect(choiceToLoggingOnlyScope("output")).toBe("output");

      expect(getLoggingOnlyScopeUpdate({ logging_only_scope: "input" }, "input", false)).toEqual({});
      expect(getLoggingOnlyScopeUpdate({ logging_only_scope: "input" }, "output", false)).toEqual({
        logging_only_scope: "output",
        logging_only_continue_on_input_failure: false,
      });
      expect(getLoggingOnlyScopeUpdate({ logging_only_scope: "input" }, "default", false)).toEqual({
        logging_only_scope: null,
        logging_only_continue_on_input_failure: false,
      });
      expect(getLoggingOnlyScopeUpdate(undefined, "default", true)).toEqual({
        logging_only_scope: null,
        logging_only_continue_on_input_failure: true,
      });
      expect(
        getLoggingOnlyScopeUpdate(
          { logging_only_scope: "input", logging_only_continue_on_input_failure: true },
          "input",
          false,
        ),
      ).toEqual({});
      expect(getLoggingOnlyScopeUpdate({ logging_only_continue_on_input_failure: true }, "default", true)).toEqual({});
      expect(getLoggingOnlyScopeUpdate({ logging_only_continue_on_input_failure: true }, "default", false)).toEqual({
        logging_only_scope: null,
        logging_only_continue_on_input_failure: false,
      });
    });

    it("reads the continue toggle from the stored flag", () => {
      expect(loggingOnlyContinueFromParams({ logging_only_continue_on_input_failure: true })).toBe(true);
      expect(loggingOnlyContinueFromParams({ logging_only_scope: "input" })).toBe(false);
      expect(
        loggingOnlyContinueFromParams({ logging_only_scope: "input", logging_only_continue_on_input_failure: true }),
      ).toBe(false);
      expect(loggingOnlyContinueFromParams({ logging_only_continue_on_input_failure: false })).toBe(false);
      expect(loggingOnlyContinueFromParams(undefined)).toBe(false);
      expect(loggingOnlyContinueFromParams(null)).toBe(false);
    });

    it("formats every scope and falls back to default for missing or unknown values", () => {
      expect(formatLoggingOnlyScope("input")).toBe("Input only (request)");
      expect(formatLoggingOnlyScope("output")).toBe("Output only (response)");
      expect(formatLoggingOnlyScope(undefined)).toBe("Default (request and response)");
      expect(formatLoggingOnlyScope(null)).toBe("Default (request and response)");
      expect(formatLoggingOnlyScope("invalid")).toBe("Default (request and response)");
    });

    it("detects logging_only in string, array, and tagged mode values", () => {
      expect(modeIncludesLoggingOnly("logging_only")).toBe(true);
      expect(modeIncludesLoggingOnly(["pre_call", "logging_only"])).toBe(true);
      expect(
        modeIncludesLoggingOnly({
          tags: { "Service-Type: internal-service": "logging_only" },
          default: "pre_call",
        }),
      ).toBe(true);
      expect(modeIncludesLoggingOnly("pre_call")).toBe(false);
    });

    it("filters directional options for unsupported providers and keeps all options otherwise", () => {
      expect(getLoggingOnlyScopeOptions(false).map((option) => option.value)).toEqual(["default"]);
      expect(getLoggingOnlyScopeOptions(true).map((option) => option.value)).toEqual(["default", "input", "output"]);

      expect(
        supportsDirectionalLoggingOnlyScope(
          { providers_without_directional_logging_only_scope: ["tool_permission"] },
          "ToolPermission",
        ),
      ).toBe(false);
      expect(
        supportsDirectionalLoggingOnlyScope(
          { providers_without_directional_logging_only_scope: ["tool_permission"] },
          "tool_permission",
        ),
      ).toBe(false);
      expect(
        supportsDirectionalLoggingOnlyScope(
          { providers_without_directional_logging_only_scope: ["tool_permission"] },
          "LlmAsAJudge",
        ),
      ).toBe(true);
      expect(
        supportsDirectionalLoggingOnlyScope(
          { providers_without_directional_logging_only_scope: ["tool_permission"] },
          "unknown-provider",
        ),
      ).toBe(true);
      expect(supportsDirectionalLoggingOnlyScope(null, "ToolPermission")).toBe(true);
      expect(getLoggingOnlyScopeOptions(supportsDirectionalLoggingOnlyScope(null, "ToolPermission"))).toEqual(
        getLoggingOnlyScopeOptions(true),
      );
    });
  });

  describe("skipSystemMessageToChoice / choiceToSkipSystemForCreate", () => {
    it("maps API values to form choices and back for create", () => {
      expect(skipSystemMessageToChoice(undefined)).toBe("inherit");
      expect(skipSystemMessageToChoice(null)).toBe("inherit");
      expect(skipSystemMessageToChoice(true)).toBe("yes");
      expect(skipSystemMessageToChoice(false)).toBe("no");

      expect(choiceToSkipSystemForCreate("inherit")).toBeUndefined();
      expect(choiceToSkipSystemForCreate(undefined)).toBeUndefined();
      expect(choiceToSkipSystemForCreate("yes")).toBe(true);
      expect(choiceToSkipSystemForCreate("no")).toBe(false);
    });
  });

  describe("skipToolMessageToChoice / choiceToSkipToolForCreate", () => {
    it("maps API values to form choices and back for create", () => {
      expect(skipToolMessageToChoice(undefined)).toBe("inherit");
      expect(skipToolMessageToChoice(null)).toBe("inherit");
      expect(skipToolMessageToChoice(true)).toBe("yes");
      expect(skipToolMessageToChoice(false)).toBe("no");

      expect(choiceToSkipToolForCreate("inherit")).toBeUndefined();
      expect(choiceToSkipToolForCreate(undefined)).toBeUndefined();
      expect(choiceToSkipToolForCreate("yes")).toBe(true);
      expect(choiceToSkipToolForCreate("no")).toBe(false);
    });
  });

  describe("stream_scope helpers", () => {
    it("treats omitted config as both for every mode", () => {
      expect(streamScopeForMode(undefined, "pre_call")).toBe("both");
      expect(streamScopeByModeFromConfig(undefined, ["pre_call", "post_call"])).toEqual({
        pre_call: "both",
        post_call: "both",
      });
    });

    it("applies a scalar to every selected mode and omits both-only payloads", () => {
      expect(streamScopeForMode("streaming", "post_call")).toBe("streaming");
      expect(streamScopePayload(["pre_call", "post_call"], { pre_call: "both", post_call: "both" })).toBeUndefined();
      expect(streamScopePayload(["pre_call", "post_call"], { pre_call: "streaming", post_call: "streaming" })).toBe(
        "streaming",
      );
    });

    it("keeps a mixed map instead of collapsing it to a scalar", () => {
      expect(streamScopePayload(["pre_call", "post_call"], { pre_call: "both", post_call: "streaming" })).toEqual({
        post_call: "streaming",
      });
    });

    it("formats scalar and per-mode stream scopes for display", () => {
      expect(formatGuardrailStreamScope(undefined)).toBe("");
      expect(formatGuardrailStreamScope("both")).toBe("Streaming and non-streaming");
      expect(formatGuardrailStreamScope("non_streaming")).toBe("Non-streaming only");
      expect(formatGuardrailStreamScope({ post_call: "streaming", pre_call: "both" })).toBe(
        "post_call: Streaming only, pre_call: Streaming and non-streaming",
      );
    });

    it("emits both on update only when a prior restriction is cleared", () => {
      expect(streamScopeForUpdate(["post_call"], { post_call: "streaming" }, undefined)).toBe("streaming");
      expect(streamScopeForUpdate(["post_call"], { post_call: "both" }, "streaming")).toBe("both");
      expect(streamScopeForUpdate(["post_call"], { post_call: "both" }, undefined)).toBeUndefined();
    });

    it("keeps stored restrictions for modes outside the current selection", () => {
      expect(
        streamScopeForUpdate(
          ["pre_call"],
          { pre_call: "streaming" },
          { pre_call: "streaming", post_call: "non_streaming" },
        ),
      ).toBeUndefined();
      expect(
        streamScopeForUpdate(["pre_call"], { pre_call: "both" }, { pre_call: "streaming", post_call: "non_streaming" }),
      ).toEqual({ post_call: "non_streaming" });
    });
  });
});
