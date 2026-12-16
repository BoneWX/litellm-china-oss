import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { renderWithProviders } from "../../../../../tests/test-utils";
import type { CodeAuditRun, CodeAuditRunDetailResponse } from "@/components/networking";
import { CodeAuditDetailsDrawer } from "./CodeAuditDetailsDrawer";

const { getCodeAuditRunDetailMock, uiSpendLogsCallMock } = vi.hoisted(() => ({
  getCodeAuditRunDetailMock: vi.fn(),
  uiSpendLogsCallMock: vi.fn(),
}));

vi.mock("@/components/networking", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/components/networking")>();
  return {
    ...actual,
    getCodeAuditRunDetail: getCodeAuditRunDetailMock,
    uiSpendLogsCall: uiSpendLogsCallMock,
  };
});

const run: CodeAuditRun = {
  request_id: "req-audit-1",
  guardrail_name: "code-audit",
  timestamp: "2026-12-01T08:00:00Z",
  action: "flag",
  audit_status: "flagged",
  model: "deepseek-flash",
  user_id: "user-1",
  user_email: "audit@example.com",
  team_id: "team-1",
  key_alias: "ci-key",
  team_alias: "security-team",
  primary_rule_id: "dynamic_code_execution",
  primary_severity: "high",
  finding_count: 1,
  latency_ms: 4,
};

const detailResponse: CodeAuditRunDetailResponse = {
  run: {
    ...run,
    run_id: "run-1",
    guardrail_id: "guardrail-1",
    api_key: "hashed-key",
    input_type: "request",
    stream: false,
    finished_at: "2026-12-01T08:00:01Z",
  },
  findings: [
    {
      finding_id: "finding-1",
      request_id: "req-audit-1",
      guardrail_name: "code-audit",
      rule_id: "dynamic_code_execution",
      severity: "high",
      category: "code_execution",
      location: "messages[1].content",
      message: "Dynamic code execution can run untrusted input",
      evidence: {
        message_index: 1,
        content_index: 2,
        occurrence_count: 2,
        matches: [
          {
            start: 28,
            end: 33,
            line: 2,
            column: 5,
            matched_text: "eval(",
            excerpt: "    eval(user_input)",
          },
          {
            start: 48,
            end: 53,
            line: 3,
            column: 5,
            matched_text: "eval(",
            excerpt: "    eval(untrusted)",
          },
        ],
      },
      created_at: "2026-12-01T08:00:00Z",
    },
  ],
};

describe("CodeAuditDetailsDrawer", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    getCodeAuditRunDetailMock.mockResolvedValue(detailResponse);
    uiSpendLogsCallMock.mockResolvedValue({ data: [] });
  });

  it("shows retained user identity and findings without the original spend log", async () => {
    renderWithProviders(
      <CodeAuditDetailsDrawer
        open
        run={run}
        accessToken="sk-test"
        startDate="2026-12-01"
        endDate="2026-12-01"
        onClose={vi.fn()}
        onOpenOriginalLog={vi.fn()}
      />,
    );

    expect(await screen.findByText("Audit Details")).toBeInTheDocument();
    expect(await screen.findByText("audit@example.com")).toBeInTheDocument();
    expect(screen.getByText("security-team")).toBeInTheDocument();
    expect(screen.getByText("dynamic_code_execution")).toBeInTheDocument();
    expect(screen.getByText("Line 2, column 5")).toBeInTheDocument();
    expect(screen.getAllByText("eval(")).toHaveLength(2);
    expect(screen.getByText("This rule matched 2 times in this content block")).toBeInTheDocument();
    expect(uiSpendLogsCallMock).not.toHaveBeenCalled();
  });

  it("keeps audit details visible and explains when the original log is unavailable", async () => {
    const user = userEvent.setup();
    renderWithProviders(
      <CodeAuditDetailsDrawer
        open
        run={run}
        accessToken="sk-test"
        startDate="2026-12-01"
        endDate="2026-12-01"
        onClose={vi.fn()}
        onOpenOriginalLog={vi.fn()}
      />,
    );

    await screen.findByText("audit@example.com");
    await user.click(screen.getByRole("button", { name: "View original request log" }));

    expect(
      await screen.findByText(
        "The original request log has expired, is unavailable, or is not visible to this account. The retained audit details above are unaffected.",
      ),
    ).toBeInTheDocument();
    expect(screen.getByText("audit@example.com")).toBeInTheDocument();
  });
});
