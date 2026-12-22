import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { BudgetNoticeThresholdsEditor, BudgetNoticeThresholdsList } from "./BudgetNoticeThresholdsEditor";

describe("BudgetNoticeThresholdsList", () => {
  it("renders previews from the provided opening template with backend formatting and content separator", () => {
    render(
      <BudgetNoticeThresholdsList
        thresholds={[
          { amount: 1000, content: "请关注余额" },
          { amount: 2.5, content: "" },
        ]}
        prefixTemplate="提醒：该 Key 累计消费已达到 ￥${threshold}"
      />,
    );

    expect(screen.getByText("提醒：该 Key 累计消费已达到 ￥1000，请关注余额")).toBeInTheDocument();
    expect(screen.getByText("提醒：该 Key 累计消费已达到 ￥2.5")).toBeInTheDocument();
  });

  it("uses the built-in default template when no team template is configured", () => {
    render(<BudgetNoticeThresholdsList thresholds={[{ amount: 300, content: "请及时充值" }]} />);

    expect(screen.getByText("当前 Key 已达到 ￥300 金额档位，请及时充值")).toBeInTheDocument();
  });
});

describe("BudgetNoticeThresholdsEditor", () => {
  it("renders the final preview with the effective template and normalized content", () => {
    render(
      <BudgetNoticeThresholdsEditor
        value={[
          { amount: 100, content: "  请关注余额  " },
          { amount: null, content: "" },
        ]}
        onChange={vi.fn()}
        prefixTemplate="提醒：累计达到 ￥${threshold}"
      />,
    );

    expect(screen.getByText("提醒：累计达到 ￥100，请关注余额")).toBeInTheDocument();
    expect(screen.getByText("Enter an amount to preview the notice")).toBeInTheDocument();
  });
});
