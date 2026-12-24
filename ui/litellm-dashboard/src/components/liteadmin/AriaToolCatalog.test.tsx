import { act, cleanup, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import i18n from "@/i18n/i18n";
import { AriaToolCatalog } from "./AriaToolCatalog";

const ADMIN_ACCESS = { mode: "admin", licensed: true } as const;
const TOOL_NAME = "analyze_user_spend_anomalies";
const TOOL_DESCRIPTION = "对比指定用户当前周期与上一等长周期，分析费用变化和请求元数据模式。";
const TOOL_HELP =
  "结合用量汇总和有界请求元数据，比较指定用户当前周期与前一等长周期的消费增长、上下文规模、输入输出比、缓存复用、失败率、费用集中度和服务商分流。统计信号只用于辅助排查，不能单独证明异常使用，也不读取提示词或响应正文。";

async function openCatalog() {
  const user = userEvent.setup();
  render(<AriaToolCatalog access={ADMIN_ACCESS} />);
  await user.click(screen.getByRole("button", { name: "查看 Aria 工具" }));
  const dialog = await screen.findByRole("dialog", { name: "Aria 工具" });
  return { dialog, user };
}

describe("AriaToolCatalog localization", () => {
  beforeEach(async () => {
    await i18n.changeLanguage("zh-CN");
  });

  afterEach(async () => {
    cleanup();
    await i18n.changeLanguage("en");
  });

  it("localizes the tool list and shows detailed Chinese help on hover", async () => {
    const { dialog, user } = await openCatalog();

    expect(within(dialog).getByText("当前管理员可用的工具。本仓库包含 4 个自定义工具。")).toBeInTheDocument();
    expect(within(dialog).getByText(TOOL_NAME)).toBeInTheDocument();
    expect(within(dialog).getByText(TOOL_DESCRIPTION)).toBeInTheDocument();
    expect(within(dialog).getAllByText("成本分析")).toHaveLength(2);
    expect(within(dialog).getByText("用户行为")).toBeInTheDocument();
    expect(within(dialog).getAllByText("自定义")).toHaveLength(4);
    expect(within(dialog).getAllByText("内置")).toHaveLength(34);
    expect(within(dialog).getAllByRole("button", { name: /^查看 .+ 的详细说明$/ })).toHaveLength(38);
    expect(screen.queryByText(TOOL_HELP)).not.toBeInTheDocument();

    await user.hover(within(dialog).getByRole("button", { name: `查看 ${TOOL_NAME} 的详细说明` }));

    expect(await screen.findByText(TOOL_HELP)).toBeVisible();
  });

  it("reveals each tool explanation on keyboard focus", async () => {
    const { dialog } = await openCatalog();
    const help = within(dialog).getByRole("button", { name: `查看 ${TOOL_NAME} 的详细说明` });

    act(() => help.focus());

    expect(await screen.findByText(TOOL_HELP)).toBeVisible();
  });

  it("uses the corresponding English labels and help when the locale is English", async () => {
    await i18n.changeLanguage("en");
    const user = userEvent.setup();
    render(<AriaToolCatalog access={ADMIN_ACCESS} />);

    await user.click(screen.getByRole("button", { name: "View Aria tools" }));
    const dialog = await screen.findByRole("dialog", { name: "Aria tools" });

    expect(within(dialog).getAllByText("Cost analysis")).toHaveLength(2);
    expect(within(dialog).getAllByText("Custom")).toHaveLength(4);
    await user.hover(within(dialog).getByRole("button", { name: `View help for ${TOOL_NAME}` }));

    expect(await screen.findByText(/Compares one user's current period/)).toBeVisible();
    expect(screen.queryByText(/结合用量汇总/)).not.toBeInTheDocument();
  });
});
