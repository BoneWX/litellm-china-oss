import { describe, expect, it } from "vitest";
import { GUARDRAIL_PRESETS } from "./guardrail_garden_configs";
import { ALL_CARDS, DECISION_MODEL_CARDS, LITELLM_CONTENT_FILTER_CARDS } from "./guardrail_garden_data";

describe("guardrail_garden_data logos", () => {
  it("does not include partner guardrail cards", () => {
    expect(ALL_CARDS.some((card) => card.category === "partner")).toBe(false);
  });

  it("uses the LiteLLM logo for every content filter card", () => {
    for (const card of LITELLM_CONTENT_FILTER_CARDS) {
      expect(card.logo, `card ${card.id}`).toContain("litellm_monogram.svg");
    }
  });

  it("uses each decision model card's provider logo", () => {
    const expected: Record<string, string> = {
      dm_typesafe_jev: "typesafe.png",
      dm_perplexity: "perplexity-ai.svg",
      dm_microsoft: "microsoft_azure.svg",
      dm_openai: "openai_small.svg",
      dm_databricks: "databricks.svg",
    };
    expect(new Set(DECISION_MODEL_CARDS.map((card) => card.id))).toEqual(new Set(Object.keys(expected)));
    for (const card of DECISION_MODEL_CARDS) {
      expect(card.logo, `card ${card.id}`).toContain(expected[card.id]);
    }
  });

  it("bundles every card logo instead of referencing runtime /ui asset paths", () => {
    for (const card of ALL_CARDS) {
      expect(card.logo, `card ${card.id}`).not.toBe("");
      expect(card.logo, `card ${card.id}`).not.toContain("/ui/assets/logos/");
    }
  });
});

describe("decision model presets", () => {
  it("opens each decision model card as a pre_call Decision Model guardrail scoped to its provider", () => {
    const expectedProviders: Record<string, string> = {
      dm_typesafe_jev: "typesafe",
      dm_perplexity: "perplexity",
      dm_microsoft: "azure_ai",
      dm_openai: "openai",
      dm_databricks: "databricks",
    };
    for (const card of DECISION_MODEL_CARDS) {
      const expectedPreset = {
        provider: "DecisionModel",
        guardrailNameSuggestion: card.name,
        mode: "pre_call",
        defaultOn: false,
        decisionProvider: expectedProviders[card.id],
      };
      expect(GUARDRAIL_PRESETS[card.id], `card ${card.id}`).toEqual(expectedPreset);
    }
  });
});
