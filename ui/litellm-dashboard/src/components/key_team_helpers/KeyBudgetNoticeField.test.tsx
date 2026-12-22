import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { KeyBudgetNoticeField } from "./KeyBudgetNoticeField";

describe("KeyBudgetNoticeField", () => {
  it("renders inherited team threshold previews with the team opening template", () => {
    render(
      <KeyBudgetNoticeField
        hasTeam
        inheritTeamDefault
        onInheritTeamDefaultChange={vi.fn()}
        teamThresholds={[
          { amount: 100, content: "请关注余额" },
          { amount: 300, content: "" },
        ]}
        prefixTemplate="提醒：累计达到 ￥${threshold}"
        customThresholds={[]}
        onCustomThresholdsChange={vi.fn()}
      />,
    );

    expect(screen.getByText("提醒：累计达到 ￥100，请关注余额")).toBeInTheDocument();
    expect(screen.getByText("提醒：累计达到 ￥300")).toBeInTheDocument();
  });

  it("renders key custom threshold previews with the team opening template", () => {
    render(
      <KeyBudgetNoticeField
        hasTeam
        inheritTeamDefault={false}
        onInheritTeamDefaultChange={vi.fn()}
        teamThresholds={[{ amount: 100, content: "" }]}
        prefixTemplate="提醒：累计达到 ￥${threshold}"
        customThresholds={[{ amount: 200, content: "请及时充值" }]}
        onCustomThresholdsChange={vi.fn()}
      />,
    );

    expect(screen.getByText("提醒：累计达到 ￥200，请及时充值")).toBeInTheDocument();
  });

  it("uses the built-in default template for a personal key", () => {
    render(
      <KeyBudgetNoticeField
        hasTeam={false}
        inheritTeamDefault={false}
        onInheritTeamDefaultChange={vi.fn()}
        teamThresholds={[]}
        customThresholds={[{ amount: 50, content: "" }]}
        onCustomThresholdsChange={vi.fn()}
      />,
    );

    expect(screen.getByText("当前 Key 已达到 ￥50 金额档位")).toBeInTheDocument();
  });
});
