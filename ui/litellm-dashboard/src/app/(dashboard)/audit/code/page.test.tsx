import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { renderWithProviders } from "../../../../../tests/test-utils";
import CodeAuditPage from "./page";

const { useAuthorizedMock, useCanMock, getGuardrailsListMock, getCodeAuditOverviewMock, getCodeAuditRunsMock } =
  vi.hoisted(() => ({
    useAuthorizedMock: vi.fn(),
    useCanMock: vi.fn(),
    getGuardrailsListMock: vi.fn(),
    getCodeAuditOverviewMock: vi.fn(),
    getCodeAuditRunsMock: vi.fn(),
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
    getCodeAuditOverview: getCodeAuditOverviewMock,
    getCodeAuditRuns: getCodeAuditRunsMock,
  };
});

vi.mock("@/components/logs/detail", () => ({
  LogDetailsDrawer: () => null,
}));

vi.mock("./CodeAuditDetailsDrawer", () => ({
  CodeAuditDetailsDrawer: ({ open, run }: { open: boolean; run: { request_id: string } | null }) =>
    open && run ? <div>{`Audit detail ${run.request_id}`}</div> : null,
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
    getCodeAuditOverviewMock.mockResolvedValue({
      total_runs: 2,
      flagged_runs: 1,
      blocked_runs: 0,
      passed_runs: 1,
    });
    const allRuns = [
      {
        request_id: "req-1",
        guardrail_name: "code-audit",
        timestamp: "2026-11-30T08:00:00Z",
        action: "flag",
        audit_status: "flagged",
        latency_ms: 4,
        model: "deepseek-flash",
        user_id: "user-1",
        user_email: "audit@example.com",
        team_id: "team-1",
        key_alias: "ci-key",
        team_alias: "security-team",
        primary_rule_id: "dynamic_code_execution",
        primary_severity: "high",
        finding_count: 1,
      },
      {
        request_id: "req-2",
        guardrail_name: "code-audit",
        timestamp: "2026-11-30T08:01:00Z",
        action: "allow",
        audit_status: "passed",
        latency_ms: 3,
        model: "deepseek-flash",
        user_id: "user-1",
        user_email: "audit@example.com",
        team_id: "team-1",
        key_alias: "ci-key",
        team_alias: "security-team",
        primary_rule_id: null,
        primary_severity: null,
        finding_count: 0,
      },
    ];
    getCodeAuditRunsMock.mockImplementation((_accessToken: string, options: { auditStatus?: string } = {}) => {
      const runs = options.auditStatus ? allRuns.filter((run) => run.audit_status === options.auditStatus) : allRuns;
      return Promise.resolve({
        runs,
        total: runs.length,
        page: 1,
        page_size: 100,
      });
    });
  });

  it("shows code audit metrics and findings", async () => {
    renderWithProviders(<CodeAuditPage />);

    expect(await screen.findByRole("heading", { name: /Code Audit/ })).toBeInTheDocument();
    expect(await screen.findByText("2")).toBeInTheDocument();
    expect(screen.getAllByText("Flagged").length).toBeGreaterThan(0);
    expect(await screen.findByText("dynamic_code_execution")).toBeInTheDocument();
  });

  it("filters findings by action", async () => {
    const user = userEvent.setup();
    renderWithProviders(<CodeAuditPage />);

    await screen.findByText("dynamic_code_execution");
    await user.click(screen.getByRole("button", { name: "Passed" }));

    await waitFor(() => {
      expect(getCodeAuditRunsMock).toHaveBeenCalledWith(
        "sk-test",
        expect.objectContaining({
          auditStatus: "passed",
        }),
      );
    });
    expect(screen.queryByText("dynamic_code_execution")).not.toBeInTheDocument();
    expect(await screen.findByText(/req-2/)).toBeInTheDocument();
  });

  it("shows the enabled audit rules in a tooltip", async () => {
    const user = userEvent.setup();
    renderWithProviders(<CodeAuditPage />);

    await user.hover(await screen.findByLabelText("View audit rules"));

    expect(await screen.findByText("Flagged code patterns")).toBeInTheDocument();
    expect(screen.getByText(/Dynamic execution/)).toBeInTheDocument();
    expect(screen.getByText(/Disabled TLS verification/)).toBeInTheDocument();
  });

  it("opens the independent audit detail instead of requiring the original spend log", async () => {
    const user = userEvent.setup();
    renderWithProviders(<CodeAuditPage />);

    await user.click(await screen.findByText("dynamic_code_execution"));

    expect(await screen.findByText("Audit detail req-1")).toBeInTheDocument();
  });
});
