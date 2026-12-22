import { describe, expect, it } from "vitest";
import {
  BUDGET_NOTICE_DEFAULT_PREFIX_TEMPLATE,
  BUDGET_NOTICE_THRESHOLD_PLACEHOLDER,
  formatBudgetNoticeAmount,
  INHERIT_TEAM_BUDGET_NOTICE_KEY,
  KEY_BUDGET_NOTICE_THRESHOLDS_KEY,
  MAX_BUDGET_NOTICE_CONTENT_LENGTH,
  MAX_BUDGET_NOTICE_PREFIX_TEMPLATE_LENGTH,
  normalizeBudgetNoticeContent,
  normalizeBudgetNoticePrefixTemplate,
  normalizeBudgetNoticeThresholds,
  readTeamBudgetNoticePrefixTemplate,
  readTeamKeyBudgetNoticePeriod,
  renderBudgetNoticePreview,
  resolveBudgetNoticeSettings,
  sanitizeBudgetNoticePrefixTemplateInput,
  TEAM_BUDGET_NOTICE_PREFIX_TEMPLATE_KEY,
  TEAM_BUDGET_NOTICE_THRESHOLDS_KEY,
  TEAM_KEY_BUDGET_NOTICE_PERIOD_KEY,
  validateBudgetNoticePrefixTemplate,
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
          [TEAM_BUDGET_NOTICE_PREFIX_TEMPLATE_KEY]: "提醒：累计达到 ￥${threshold}",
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
      prefixTemplate: "提醒：累计达到 ￥${threshold}",
    });
  });

  it("uses only key thresholds after inheritance is disabled", () => {
    expect(
      resolveBudgetNoticeSettings({
        keyMetadata: {
          [INHERIT_TEAM_BUDGET_NOTICE_KEY]: false,
          [KEY_BUDGET_NOTICE_THRESHOLDS_KEY]: [{ amount: 200, content: "Key 提示" }],
        },
        teamMetadata: {
          [TEAM_BUDGET_NOTICE_THRESHOLDS_KEY]: [100, 300],
          [TEAM_BUDGET_NOTICE_PREFIX_TEMPLATE_KEY]: "提醒：该 Key 已达到 ￥${threshold}",
        },
        hasTeam: true,
      }),
    ).toEqual({
      inheritTeamDefault: false,
      source: "key",
      thresholds: [{ amount: 200, content: "Key 提示" }],
      prefixTemplate: "提醒：该 Key 已达到 ￥${threshold}",
    });
  });

  it("does not inherit team thresholds for a personal key", () => {
    expect(
      resolveBudgetNoticeSettings({
        keyMetadata: { [KEY_BUDGET_NOTICE_THRESHOLDS_KEY]: [50] },
        teamMetadata: {
          [TEAM_BUDGET_NOTICE_THRESHOLDS_KEY]: [100],
          [TEAM_BUDGET_NOTICE_PREFIX_TEMPLATE_KEY]: "提醒：该 Key 已达到 ￥${threshold}",
        },
        hasTeam: false,
      }),
    ).toEqual({
      inheritTeamDefault: false,
      source: "key",
      thresholds: [{ amount: 50, content: "" }],
      prefixTemplate: BUDGET_NOTICE_DEFAULT_PREFIX_TEMPLATE,
    });
  });

  it("reports no notice source when an inheriting key has no configured team defaults", () => {
    expect(
      resolveBudgetNoticeSettings({
        keyMetadata: { [KEY_BUDGET_NOTICE_THRESHOLDS_KEY]: [50] },
        teamMetadata: {},
        hasTeam: true,
      }),
    ).toEqual({
      inheritTeamDefault: true,
      source: "none",
      thresholds: [],
      prefixTemplate: BUDGET_NOTICE_DEFAULT_PREFIX_TEMPLATE,
    });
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

describe("budget notice prefix templates", () => {
  it("accepts a trimmed custom sentence with the threshold placeholder and rejects invalid templates", () => {
    expect(normalizeBudgetNoticePrefixTemplate("  提醒：该 Key 累计消费已达到 ￥${threshold}  ")).toBe(
      "提醒：该 Key 累计消费已达到 ￥${threshold}",
    );
    expect(normalizeBudgetNoticePrefixTemplate("")).toBeNull();
    expect(normalizeBudgetNoticePrefixTemplate("   ")).toBeNull();
    expect(normalizeBudgetNoticePrefixTemplate(null)).toBeNull();
    expect(validateBudgetNoticePrefixTemplate("固定文案")).toEqual({
      template: null,
      error: "missing-placeholder",
    });
    expect(validateBudgetNoticePrefixTemplate("金额 ${amount}")).toEqual({
      template: null,
      error: "missing-placeholder",
    });
    expect(validateBudgetNoticePrefixTemplate("${threshold} ${amount}")).toEqual({
      template: null,
      error: "invalid-placeholder",
    });
    expect(validateBudgetNoticePrefixTemplate(`第一行\n${BUDGET_NOTICE_THRESHOLD_PLACEHOLDER}`)).toEqual({
      template: null,
      error: "control-characters",
    });
    expect(validateBudgetNoticePrefixTemplate(`提醒${BUDGET_NOTICE_THRESHOLD_PLACEHOLDER}\u2028下一行`)).toEqual({
      template: null,
      error: "control-characters",
    });

    const atLimit = `${"a".repeat(MAX_BUDGET_NOTICE_PREFIX_TEMPLATE_LENGTH - BUDGET_NOTICE_THRESHOLD_PLACEHOLDER.length)}${BUDGET_NOTICE_THRESHOLD_PLACEHOLDER}`;
    expect(normalizeBudgetNoticePrefixTemplate(atLimit)).toBe(atLimit);
    expect(validateBudgetNoticePrefixTemplate(`a${atLimit}`)).toEqual({
      template: null,
      error: "too-long",
    });
    expect(sanitizeBudgetNoticePrefixTemplateInput(`提醒\n${BUDGET_NOTICE_THRESHOLD_PLACEHOLDER}\t`)).toBe(
      `提醒${BUDGET_NOTICE_THRESHOLD_PLACEHOLDER}`,
    );
  });

  it("falls back to the built-in default when the team template is absent, blank, or invalid", () => {
    expect(readTeamBudgetNoticePrefixTemplate(undefined)).toBe(BUDGET_NOTICE_DEFAULT_PREFIX_TEMPLATE);
    expect(readTeamBudgetNoticePrefixTemplate({ [TEAM_BUDGET_NOTICE_PREFIX_TEMPLATE_KEY]: null })).toBe(
      BUDGET_NOTICE_DEFAULT_PREFIX_TEMPLATE,
    );
    expect(readTeamBudgetNoticePrefixTemplate({ [TEAM_BUDGET_NOTICE_PREFIX_TEMPLATE_KEY]: "没有占位符" })).toBe(
      BUDGET_NOTICE_DEFAULT_PREFIX_TEMPLATE,
    );
    expect(
      readTeamBudgetNoticePrefixTemplate({
        [TEAM_BUDGET_NOTICE_PREFIX_TEMPLATE_KEY]: " 提醒：累计达到 ￥${threshold} ",
      }),
    ).toBe("提醒：累计达到 ￥${threshold}");
  });

  it("writes a normalized custom opening template and removes it when cleared or whitespace", () => {
    expect(
      withTeamBudgetNoticeMetadata(
        { existing: true },
        [{ amount: 100, content: "" }],
        null,
        "  提醒：累计达到 ￥${threshold}  ",
      ),
    ).toEqual({
      existing: true,
      [TEAM_BUDGET_NOTICE_THRESHOLDS_KEY]: [{ amount: 100, content: "" }],
      [TEAM_BUDGET_NOTICE_PREFIX_TEMPLATE_KEY]: "提醒：累计达到 ￥${threshold}",
    });
    expect(
      withTeamBudgetNoticeMetadata(
        {
          existing: true,
          [TEAM_BUDGET_NOTICE_THRESHOLDS_KEY]: [100],
          [TEAM_BUDGET_NOTICE_PREFIX_TEMPLATE_KEY]: "提醒：累计达到 ￥${threshold}",
        },
        [{ amount: 100, content: "" }],
        null,
        "   ",
      ),
    ).toEqual({
      existing: true,
      [TEAM_BUDGET_NOTICE_THRESHOLDS_KEY]: [{ amount: 100, content: "" }],
    });
    expect(withTeamBudgetNoticeMetadata({ existing: true }, [], null, "没有占位符")).toEqual({
      existing: true,
    });
  });

  it("renders the effective template, backend-formatted threshold, and appended normalized content", () => {
    expect(renderBudgetNoticePreview("提醒：该 Key 已达到 ￥${threshold} 金额档位", 1000, "  请及时充值  ")).toBe(
      "提醒：该 Key 已达到 ￥1000 金额档位，请及时充值",
    );
    expect(renderBudgetNoticePreview("￥${threshold} 与 ￥${threshold}", 2.5, "请关注\n余额")).toBe(
      "￥2.5 与 ￥2.5，请关注余额",
    );
    expect(renderBudgetNoticePreview(undefined, 300, "")).toBe("当前 Key 已达到 ￥300 金额档位");
    expect(renderBudgetNoticePreview("没有占位符", 300, "请及时充值")).toBe(
      "当前 Key 已达到 ￥300 金额档位，请及时充值",
    );
    expect(formatBudgetNoticeAmount(1000)).toBe("1000");
    expect(formatBudgetNoticeAmount(2.5)).toBe("2.5");
    expect(formatBudgetNoticeAmount(1e-5)).toBe("1e-05");
  });
});
