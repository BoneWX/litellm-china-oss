import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { renderWithProviders } from "../../../../../tests/test-utils";
import CodeAuditPage from "./page";

const { useAuthorizedMock, useCanMock, getGuardrailsListMock, getGuardrailsUsageLogsMock } = vi.hoisted(() => ({
  useAuthorizedMock: vi.fn(),
  useCanMock: vi.fn(),
  getGuardrailsListMock: vi.fn(),
  getGuardrailsUsageLogsMock: vi.fn(),
}));

vi.mock("@/app/(dashboard)/hooks/useAuthorized", () => ({
  default: useAuthorizedMock,
}));

vi.mock("@/app/(dashboard)/hooks/useCan", () => ({
  default: useCanMock,
}));

vi.mock("@/components/networking", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/components/networking")>();
  return {
    ...actual,
    getGuardrailsList: getGuardrailsListMock,
    getGuardrailsUsageLogs: getGuardrailsUsageLogsMock,
  };
});

vi.mock("@/components/logs/detail", () => ({
  LogDetailsDrawer: () => null,
}));

describe("CodeAuditPage", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    useAuthorizedMock.mockReturnValue({ accessToken: "sk-test" });
    useCanMock.mockReturnValue(true);
    getGuardrailsListMock.mockResolvedValue({
      guardrails: [
        {
          guardrail_id: "g-code-audit",
          guardrail_name: "code-audit",
          litellm_params: { guardrail: "code_audit", mode: ["pre_call"], default_on: true },
          guardrail_info: null,
          guardrail_definition_location: "config",
        },
      ],
    });
    getGuardrailsUsageLogsMock.mockResolvedValue({
      logs: [
        {
          id: "req-1",
          timestamp: "2026-11-30T08:00:00Z",
          action: "flagged",
          score: null,
          latency_ms: 4,
          model: "deepseek-flash",
          input_snippet: "return eval(command)",
          output_snippet: null,
          reason: "dynamic_code_execution",
        },
        {
          id: "req-2",
          timestamp: "2026-11-30T08:01:00Z",
          action: "passed",
          score: null,
          latency_ms: 3,
          model: "deepseek-flash",
          input_snippet: "def add(left, right):",
          output_snippet: null,
          reason: null,
        },
      ],
      total: 2,
      page: 1,
      page_size: 100,
    });
  });

  it("shows code audit metrics and findings", async () => {
    renderWithProviders(<CodeAuditPage />);

    expect(await screen.findByRole("heading", { name: /Code Audit/ })).toBeInTheDocument();
    expect(await screen.findByText("2")).toBeInTheDocument();
    expect(screen.getAllByText("Flagged").length).toBeGreaterThan(0);
    expect(await screen.findByText("return eval(command)")).toBeInTheDocument();
  });

  it("filters findings by action", async () => {
    const user = userEvent.setup();
    renderWithProviders(<CodeAuditPage />);

    await screen.findByText("return eval(command)");
    await user.click(screen.getByRole("button", { name: "Passed" }));

    expect(screen.queryByText("return eval(command)")).not.toBeInTheDocument();
    expect(await screen.findByText("def add(left, right):")).toBeInTheDocument();
  });

  it("shows the enabled audit rules in a tooltip", async () => {
    const user = userEvent.setup();
    renderWithProviders(<CodeAuditPage />);

    await user.hover(await screen.findByLabelText("View audit rules"));

    expect(await screen.findByText("Flagged code patterns")).toBeInTheDocument();
    expect(screen.getByText(/Dynamic execution/)).toBeInTheDocument();
    expect(screen.getByText(/Disabled TLS verification/)).toBeInTheDocument();
  });
});
