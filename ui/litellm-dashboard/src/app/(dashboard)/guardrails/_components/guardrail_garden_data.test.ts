import { describe, expect, it } from "vitest";
import { GUARDRAIL_PRESETS } from "./guardrail_garden_configs";
import { ALL_CARDS, LITELLM_CONTENT_FILTER_CARDS } from "./guardrail_garden_data";

describe("guardrail_garden_data logos", () => {
  it("does not include partner guardrail cards", () => {
    expect(ALL_CARDS.some((card) => card.category === "partner")).toBe(false);
  });

  it("uses the LiteLLM logo for every content filter card", () => {
    for (const card of LITELLM_CONTENT_FILTER_CARDS) {
      expect(card.logo, `card ${card.id}`).toContain("litellm_monogram.svg");
    }
  });

  it("bundles every card logo instead of referencing runtime /ui asset paths", () => {
    for (const card of ALL_CARDS) {
      expect(card.logo, `card ${card.id}`).not.toBe("");
      expect(card.logo, `card ${card.id}`).not.toContain("/ui/assets/logos/");
    }
  });

  it("suggests stable English identifiers for new guardrail instances", () => {
    for (const preset of Object.values(GUARDRAIL_PRESETS)) {
      expect(preset.guardrailNameSuggestion).toMatch(/^[a-z0-9]+(?:-[a-z0-9]+)*$/);
    }
    expect(GUARDRAIL_PRESETS.code_audit.guardrailNameSuggestion).toBe("code-audit");
    expect(GUARDRAIL_PRESETS.secret_redaction.guardrailNameSuggestion).toBe("secret-redaction");
  });
});
