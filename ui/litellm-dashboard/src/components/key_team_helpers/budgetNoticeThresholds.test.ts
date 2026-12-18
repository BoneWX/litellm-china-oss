import { describe, expect, it } from "vitest";
import {
  INHERIT_TEAM_BUDGET_NOTICE_KEY,
  KEY_BUDGET_NOTICE_THRESHOLDS_KEY,
  normalizeBudgetNoticeThresholds,
  resolveBudgetNoticeSettings,
  TEAM_BUDGET_NOTICE_THRESHOLDS_KEY,
  withTeamBudgetNoticeMetadata,
} from "./budgetNoticeThresholds";

describe("normalizeBudgetNoticeThresholds", () => {
  it("keeps positive finite unique amounts in ascending order and ignores invalid rows", () => {
    expect(
      normalizeBudgetNoticeThresholds([300, "100", 0, -1, Number.NaN, Number.POSITIVE_INFINITY, "", 100, 200.5]),
    ).toEqual([100, 200.5, 300]);
  });

  it("caps the configured list at twenty thresholds", () => {
    const values = Array.from({ length: 25 }, (_, index) => index + 1);
    expect(normalizeBudgetNoticeThresholds(values)).toHaveLength(20);
    expect(normalizeBudgetNoticeThresholds(values).at(-1)).toBe(20);
  });
});

describe("resolveBudgetNoticeSettings", () => {
  it("uses team defaults for a team key that has not opted out", () => {
    expect(
      resolveBudgetNoticeSettings({
        keyMetadata: { [KEY_BUDGET_NOTICE_THRESHOLDS_KEY]: [999] },
        teamMetadata: { [TEAM_BUDGET_NOTICE_THRESHOLDS_KEY]: [100, 300] },
        hasTeam: true,
      }),
    ).toEqual({ inheritTeamDefault: true, source: "team", thresholds: [100, 300] });
  });

  it("uses only key thresholds after inheritance is disabled", () => {
    expect(
      resolveBudgetNoticeSettings({
        keyMetadata: {
          [INHERIT_TEAM_BUDGET_NOTICE_KEY]: false,
          [KEY_BUDGET_NOTICE_THRESHOLDS_KEY]: [200],
        },
        teamMetadata: { [TEAM_BUDGET_NOTICE_THRESHOLDS_KEY]: [100, 300] },
        hasTeam: true,
      }),
    ).toEqual({ inheritTeamDefault: false, source: "key", thresholds: [200] });
  });

  it("does not inherit team thresholds for a personal key", () => {
    expect(
      resolveBudgetNoticeSettings({
        keyMetadata: { [KEY_BUDGET_NOTICE_THRESHOLDS_KEY]: [50] },
        teamMetadata: { [TEAM_BUDGET_NOTICE_THRESHOLDS_KEY]: [100] },
        hasTeam: false,
      }),
    ).toEqual({ inheritTeamDefault: false, source: "key", thresholds: [50] });
  });

  it("reports no notice source when an inheriting key has no configured team defaults", () => {
    expect(
      resolveBudgetNoticeSettings({
        keyMetadata: { [KEY_BUDGET_NOTICE_THRESHOLDS_KEY]: [50] },
        teamMetadata: {},
        hasTeam: true,
      }),
    ).toEqual({ inheritTeamDefault: true, source: "none", thresholds: [] });
  });
});

describe("budget notice metadata merges", () => {
  it("writes normalized team thresholds and removes the field when cleared", () => {
    expect(withTeamBudgetNoticeMetadata({ existing: true }, [300, "100", 100])).toEqual({
      existing: true,
      [TEAM_BUDGET_NOTICE_THRESHOLDS_KEY]: [100, 300],
    });
    expect(withTeamBudgetNoticeMetadata({ existing: true, [TEAM_BUDGET_NOTICE_THRESHOLDS_KEY]: [100] }, [])).toEqual({
      existing: true,
    });
  });
});
