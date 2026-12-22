import { describe, expect, it } from "vitest";
import {
  INHERIT_TEAM_BUDGET_NOTICE_KEY,
  KEY_BUDGET_NOTICE_THRESHOLDS_KEY,
  MAX_BUDGET_NOTICE_CONTENT_LENGTH,
  normalizeBudgetNoticeContent,
  normalizeBudgetNoticeThresholds,
  readTeamKeyBudgetNoticePeriod,
  resolveBudgetNoticeSettings,
  TEAM_BUDGET_NOTICE_THRESHOLDS_KEY,
  TEAM_KEY_BUDGET_NOTICE_PERIOD_KEY,
  withTeamBudgetNoticeMetadata,
} from "./budgetNoticeThresholds";

describe("normalizeBudgetNoticeThresholds", () => {
  it("normalizes amounts and optional content while ignoring invalid rows", () => {
    expect(
      normalizeBudgetNoticeThresholds([
        { amount: 300, content: "  请及时充值\n或联系管理员  " },
        "100",
        0,
        -1,
        Number.NaN,
        Number.POSITIVE_INFINITY,
        "",
        100,
        { amount: 200.5, content: "请关注余额" },
      ]),
    ).toEqual([
      { amount: 100, content: "" },
      { amount: 200.5, content: "请关注余额" },
      { amount: 300, content: "请及时充值或联系管理员" },
    ]);
  });

  it("keeps the last content when duplicate amounts are submitted together", () => {
    expect(
      normalizeBudgetNoticeThresholds([
        { amount: 100, content: "旧内容" },
        { amount: 100, content: "新内容" },
      ]),
    ).toEqual([{ amount: 100, content: "新内容" }]);
  });

  it("caps thresholds and content to their configured limits", () => {
    const values = Array.from({ length: 25 }, (_, index) => ({ amount: index + 1, content: "x" }));
    expect(normalizeBudgetNoticeThresholds(values)).toHaveLength(20);
    expect(normalizeBudgetNoticeThresholds(values).at(-1)?.amount).toBe(20);
    expect(normalizeBudgetNoticeContent("x".repeat(MAX_BUDGET_NOTICE_CONTENT_LENGTH + 20))).toHaveLength(
      MAX_BUDGET_NOTICE_CONTENT_LENGTH,
    );
    expect(normalizeBudgetNoticeContent("  please top up  ")).toBe("please top up");
    expect(normalizeBudgetNoticeContent("   ")).toBe("");
    expect(normalizeBudgetNoticeContent("请关注\u2028余额\u2029")).toBe("请关注余额");

    const contentAtBoundary = normalizeBudgetNoticeContent(`${"a".repeat(MAX_BUDGET_NOTICE_CONTENT_LENGTH - 1)}😀`);
    expect(Array.from(contentAtBoundary)).toHaveLength(MAX_BUDGET_NOTICE_CONTENT_LENGTH);
    expect(contentAtBoundary).toBe(`${"a".repeat(MAX_BUDGET_NOTICE_CONTENT_LENGTH - 1)}😀`);
  });

  it("reads legacy numeric arrays with empty content", () => {
    expect(normalizeBudgetNoticeThresholds([300, 100, 100])).toEqual([
      { amount: 100, content: "" },
      { amount: 300, content: "" },
    ]);
  });
});

describe("resolveBudgetNoticeSettings", () => {
  it("uses team defaults for a team key that has not opted out", () => {
    expect(
      resolveBudgetNoticeSettings({
        keyMetadata: { [KEY_BUDGET_NOTICE_THRESHOLDS_KEY]: [{ amount: 999, content: "key" }] },
        teamMetadata: {
          [TEAM_BUDGET_NOTICE_THRESHOLDS_KEY]: [
            { amount: 100, content: "请关注余额" },
            { amount: 300, content: "请及时充值" },
          ],
        },
        hasTeam: true,
      }),
    ).toEqual({
      inheritTeamDefault: true,
      source: "team",
      thresholds: [
        { amount: 100, content: "请关注余额" },
        { amount: 300, content: "请及时充值" },
      ],
    });
  });

  it("uses only key thresholds after inheritance is disabled", () => {
    expect(
      resolveBudgetNoticeSettings({
        keyMetadata: {
          [INHERIT_TEAM_BUDGET_NOTICE_KEY]: false,
          [KEY_BUDGET_NOTICE_THRESHOLDS_KEY]: [{ amount: 200, content: "Key 提示" }],
        },
        teamMetadata: { [TEAM_BUDGET_NOTICE_THRESHOLDS_KEY]: [100, 300] },
        hasTeam: true,
      }),
    ).toEqual({
      inheritTeamDefault: false,
      source: "key",
      thresholds: [{ amount: 200, content: "Key 提示" }],
    });
  });

  it("does not inherit team thresholds for a personal key", () => {
    expect(
      resolveBudgetNoticeSettings({
        keyMetadata: { [KEY_BUDGET_NOTICE_THRESHOLDS_KEY]: [50] },
        teamMetadata: { [TEAM_BUDGET_NOTICE_THRESHOLDS_KEY]: [100] },
        hasTeam: false,
      }),
    ).toEqual({
      inheritTeamDefault: false,
      source: "key",
      thresholds: [{ amount: 50, content: "" }],
    });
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
  it("reads only the supported member Key notice period", () => {
    expect(readTeamKeyBudgetNoticePeriod(undefined)).toBeNull();
    expect(readTeamKeyBudgetNoticePeriod({})).toBeNull();
    expect(readTeamKeyBudgetNoticePeriod({ [TEAM_KEY_BUDGET_NOTICE_PERIOD_KEY]: null })).toBeNull();
    expect(readTeamKeyBudgetNoticePeriod({ [TEAM_KEY_BUDGET_NOTICE_PERIOD_KEY]: "weekly" })).toBeNull();
    expect(readTeamKeyBudgetNoticePeriod({ [TEAM_KEY_BUDGET_NOTICE_PERIOD_KEY]: "monthly" })).toBe("monthly");
  });

  it("writes normalized thresholds with content and removes the field when cleared", () => {
    expect(
      withTeamBudgetNoticeMetadata({ existing: true }, [
        { amount: 300, content: "请及时充值" },
        { amount: "100", content: "请关注余额" },
        { amount: 100, content: "  请关注余额  " },
      ]),
    ).toEqual({
      existing: true,
      [TEAM_BUDGET_NOTICE_THRESHOLDS_KEY]: [
        { amount: 100, content: "请关注余额" },
        { amount: 300, content: "请及时充值" },
      ],
    });
    expect(withTeamBudgetNoticeMetadata({ existing: true, [TEAM_BUDGET_NOTICE_THRESHOLDS_KEY]: [100] }, [])).toEqual({
      existing: true,
    });
  });

  it("writes or removes the member Key notice period while preserving unrelated metadata", () => {
    const expected = {
      existing: true,
      unrelated: "keep",
      [TEAM_BUDGET_NOTICE_THRESHOLDS_KEY]: [{ amount: 100, content: "" }],
      [TEAM_KEY_BUDGET_NOTICE_PERIOD_KEY]: "monthly",
    };
    expect(
      withTeamBudgetNoticeMetadata({ existing: true, unrelated: "keep" }, [{ amount: 100, content: "" }], "monthly"),
    ).toEqual(expected);
    expect(
      withTeamBudgetNoticeMetadata(
        {
          existing: true,
          [TEAM_BUDGET_NOTICE_THRESHOLDS_KEY]: [100],
          [TEAM_KEY_BUDGET_NOTICE_PERIOD_KEY]: "monthly",
        },
        [],
        null,
      ),
    ).toEqual({ existing: true });
  });
});
