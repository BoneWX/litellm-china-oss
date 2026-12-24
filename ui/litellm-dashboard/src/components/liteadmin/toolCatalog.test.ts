import { describe, expect, it } from "vitest";
import { enResources, zhCNResources } from "@/i18n/resources";
import { ARIA_TOOL_CATALOG, getAriaToolCatalog } from "./toolCatalog";

const CHINESE_TEXT = /[\u3400-\u9fff]/u;

describe("Aria tool catalog", () => {
  it("should expose only the signed-in user's three usage tools", () => {
    const tools = getAriaToolCatalog({ mode: "usage", scope: { type: "user", userId: "user-1" } });

    expect(tools.map(({ name }) => name)).toEqual([
      "render_usage_chart",
      "get_usage_data",
      "get_monthly_usage_comparison",
    ]);
  });

  it("should expose global usage tools without administrative writes", () => {
    const tools = getAriaToolCatalog({ mode: "usage", scope: { type: "global" } });

    expect(tools.map(({ name }) => name)).toEqual([
      "render_usage_chart",
      "get_usage_data",
      "get_monthly_usage_comparison",
      "get_team_usage_data",
      "get_tag_usage_data",
    ]);
    expect(tools.every(({ mode }) => mode === "read")).toBe(true);
  });

  it("should list every administrator tool once and identify the four custom tools", () => {
    const tools = getAriaToolCatalog({ mode: "admin", licensed: true });
    const custom = tools.filter(({ origin }) => origin === "custom");

    expect(tools).toHaveLength(38);
    expect(new Set(tools.map(({ name }) => name)).size).toBe(tools.length);
    expect(custom.map(({ name }) => name).toSorted()).toEqual([
      "analyze_user_spend_anomalies",
      "analyze_user_workload",
      "get_monthly_usage_comparison",
      "get_session_cost_summary",
    ]);
    expect(tools.every(({ description }) => description.length > 0)).toBe(true);
  });

  it("should omit enterprise-only reports while keeping core admin and custom analysis tools for standard admins", () => {
    const tools = getAriaToolCatalog({ mode: "admin", licensed: false });
    const names = tools.map(({ name }) => name);

    expect(tools).toHaveLength(35);
    expect(names).toEqual(
      expect.arrayContaining([
        "key_create",
        "request_logs",
        "analyze_user_spend_anomalies",
        "analyze_user_workload",
        "get_monthly_usage_comparison",
        "get_session_cost_summary",
      ]),
    );
    for (const name of ["spend_report", "team_spend_report", "key_spend_report"]) {
      expect(names).not.toContain(name);
    }
  });
});

describe("Aria tool catalog localization", () => {
  it("provides English and Chinese descriptions and detailed help for every administrator tool", () => {
    for (const tool of getAriaToolCatalog({ mode: "admin", licensed: true })) {
      const english = enResources.ariaTools.tools[tool.name as keyof typeof enResources.ariaTools.tools];
      const chinese = zhCNResources.ariaTools.tools[tool.name as keyof typeof zhCNResources.ariaTools.tools];

      expect(english, tool.name).toBeDefined();
      expect(chinese, tool.name).toBeDefined();
      expect(english?.description, tool.name).toBe(tool.description);
      expect(english?.help, tool.name).not.toBe(tool.description);
      expect(chinese?.description, tool.name).toMatch(CHINESE_TEXT);
      expect(chinese?.help, tool.name).toMatch(CHINESE_TEXT);
      expect(chinese?.description, tool.name).not.toBe(english?.description);
      expect(chinese?.help, tool.name).not.toBe(english?.help);
    }
  });

  it("localizes every catalog group and access label", () => {
    const groups = new Set(ARIA_TOOL_CATALOG.map(({ group }) => group));

    for (const group of groups) expect(zhCNResources.ariaTools.groups[group]).toMatch(CHINESE_TEXT);
    for (const origin of ["builtin", "custom"] as const) {
      expect(zhCNResources.ariaTools.origins[origin]).toMatch(CHINESE_TEXT);
    }
    for (const mode of ["read", "write", "delete"] as const) {
      expect(zhCNResources.ariaTools.modes[mode]).toMatch(CHINESE_TEXT);
    }
  });
});
