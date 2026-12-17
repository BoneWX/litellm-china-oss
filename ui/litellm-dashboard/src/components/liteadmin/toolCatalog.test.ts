import { describe, expect, it } from "vitest";
import { getAriaToolCatalog } from "./toolCatalog";

describe("Aria tool catalog", () => {
  it("should expose only the signed-in user's two usage tools", () => {
    const tools = getAriaToolCatalog({ mode: "usage", scope: { type: "user", userId: "user-1" } });

    expect(tools.map(({ name }) => name)).toEqual(["render_usage_chart", "get_usage_data"]);
  });

  it("should expose global usage tools without administrative writes", () => {
    const tools = getAriaToolCatalog({ mode: "usage", scope: { type: "global" } });

    expect(tools.map(({ name }) => name)).toEqual([
      "render_usage_chart",
      "get_usage_data",
      "get_team_usage_data",
      "get_tag_usage_data",
    ]);
    expect(tools.every(({ mode }) => mode === "read")).toBe(true);
  });

  it("should list every administrator tool once and identify the two custom analysis tools", () => {
    const tools = getAriaToolCatalog({ mode: "admin" });
    const custom = tools.filter(({ origin }) => origin === "custom");

    expect(tools).toHaveLength(36);
    expect(new Set(tools.map(({ name }) => name)).size).toBe(tools.length);
    expect(custom.map(({ name }) => name).toSorted()).toEqual([
      "analyze_user_spend_anomalies",
      "get_session_cost_summary",
    ]);
    expect(tools.every(({ description }) => description.length > 0)).toBe(true);
  });
});
