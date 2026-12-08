import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { renderWithProviders } from "../../../tests/test-utils";
import EntityUsageExportModal from "./EntityUsageExportModal";
import { FULL_DETAIL_COLUMNS } from "./exportColumns";

const downloadBlob = vi.fn();

vi.mock("./utils", () => ({
  downloadBlob: (...args: unknown[]) => downloadBlob(...args),
  exportFilename: vi.fn(() => "tag_usage_daily_2025-10-01_2025-10-14.csv"),
  officialBillExportFilename: vi.fn(() => "tag_usage_daily_2025-10-01_2025-10-14_official_bill_aligned.csv"),
}));

describe("EntityUsageExportModal", () => {
  const onExport = vi.fn();
  const onOfficialBillExport = vi.fn();
  const baseProps = {
    isOpen: true,
    onClose: vi.fn(),
    entityType: "tag" as const,
    onExport,
    onOfficialBillExport,
    dateRange: { from: new Date("2025-10-01"), to: new Date("2025-10-14") },
    selectedFilters: [],
    customTitle: "Export Tag Usage",
  };

  beforeEach(() => {
    vi.clearAllMocks();
    onExport.mockResolvedValue(new Blob(["data"]));
    onOfficialBillExport.mockResolvedValue(new Blob(["aligned"]));
  });

  it("exports gateway spend with the selected type, format, and column options", async () => {
    const user = userEvent.setup();
    renderWithProviders(<EntityUsageExportModal {...baseProps} />);

    await user.click(screen.getByRole("button", { name: /Export CSV/i }));

    expect(onExport).toHaveBeenCalledWith("daily", "csv", {
      spendDecimals: 2,
      omitZeroSpend: false,
      columns: FULL_DETAIL_COLUMNS,
    });
    expect(downloadBlob).toHaveBeenCalledWith(expect.any(Blob), "tag_usage_daily_2025-10-01_2025-10-14.csv");
    expect(baseProps.onClose).toHaveBeenCalled();
  });

  it("forwards the export type the user picks", async () => {
    const user = userEvent.setup();
    renderWithProviders(<EntityUsageExportModal {...baseProps} />);

    await user.click(screen.getByRole("radio", { name: /Day-by-day breakdown by tag and key/i }));
    await user.click(screen.getByRole("button", { name: /Export CSV/i }));

    expect(onExport).toHaveBeenCalledWith("daily_with_keys", "csv", expect.any(Object));
  });

  it("keeps gateway JSON on the legacy callback contract", async () => {
    const user = userEvent.setup();
    renderWithProviders(<EntityUsageExportModal {...baseProps} />);

    await user.click(screen.getByRole("combobox", { name: "Format" }));
    await user.click(screen.getByRole("option", { name: /JSON/i }));
    await user.click(screen.getByRole("button", { name: /Export JSON/i }));

    expect(onExport).toHaveBeenCalledWith("daily", "json", undefined);
  });

  it("does not show or call the bill upload flow for gateway spend", async () => {
    const user = userEvent.setup();
    renderWithProviders(<EntityUsageExportModal {...baseProps} />);

    expect(screen.queryByLabelText("Official bill file")).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /Export CSV/i }));

    expect(onOfficialBillExport).not.toHaveBeenCalled();
  });

  it("requires a provider bill file before official aligned export", async () => {
    const user = userEvent.setup();
    renderWithProviders(<EntityUsageExportModal {...baseProps} />);

    await user.click(screen.getByRole("radio", { name: /Official bill aligned/i }));

    expect(screen.getByLabelText("Official bill file")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Export aligned CSV" })).toBeDisabled();
    expect(onOfficialBillExport).not.toHaveBeenCalled();
  });

  it("uploads the DeepSeek bill with the selected financial options", async () => {
    const user = userEvent.setup();
    renderWithProviders(<EntityUsageExportModal {...baseProps} />);
    const bill = new File(["start_time_iso,end_time_iso\n"], "deepseek-costs.csv", { type: "text/csv" });

    await user.click(screen.getByRole("radio", { name: /Official bill aligned/i }));
    await user.upload(screen.getByLabelText("Official bill file"), bill);
    await user.click(screen.getByRole("button", { name: "Export aligned CSV" }));

    const expectedRequest = {
      exportType: "daily",
      provider: "deepseek",
      file: bill,
      spendDecimals: 2,
      omitZeroSpend: true,
      columns: FULL_DETAIL_COLUMNS,
    };
    expect(onOfficialBillExport).toHaveBeenCalledWith(expectedRequest);
    expect(onExport).not.toHaveBeenCalled();
    expect(downloadBlob).toHaveBeenCalledWith(
      expect.any(Blob),
      "tag_usage_daily_2025-10-01_2025-10-14_official_bill_aligned.csv",
    );
  });

  it("rejects a bill extension that does not match the selected provider", async () => {
    const user = userEvent.setup();
    renderWithProviders(<EntityUsageExportModal {...baseProps} />);
    const wrongFile = new File(["data"], "costs.xlsx", {
      type: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    });

    await user.click(screen.getByRole("radio", { name: /Official bill aligned/i }));
    await user.upload(screen.getByLabelText("Official bill file"), wrongFile);

    expect(screen.getByRole("button", { name: "Export aligned CSV" })).toBeDisabled();
    expect(onOfficialBillExport).not.toHaveBeenCalled();
  });

  it("clears the uploaded bill after closing the modal", async () => {
    const user = userEvent.setup();
    renderWithProviders(<EntityUsageExportModal {...baseProps} />);
    const bill = new File(["data"], "deepseek-costs.csv", { type: "text/csv" });

    await user.click(screen.getByRole("radio", { name: /Official bill aligned/i }));
    await user.upload(screen.getByLabelText("Official bill file"), bill);
    await user.click(screen.getByRole("button", { name: "Cancel" }));
    await user.click(screen.getByRole("radio", { name: /Official bill aligned/i }));

    expect(screen.getByLabelText("Official bill file")).toHaveValue("");
    expect(screen.getByRole("button", { name: "Export aligned CSV" })).toBeDisabled();
  });

  it("applies the finance column preset and disables aligned export without spend", async () => {
    const user = userEvent.setup();
    renderWithProviders(<EntityUsageExportModal {...baseProps} />);

    await user.click(screen.getByRole("button", { name: "Finance default" }));
    await user.click(screen.getByRole("radio", { name: /Official bill aligned/i }));
    await user.click(screen.getByRole("checkbox", { name: "Spend (CNY)" }));

    expect(screen.getByRole("button", { name: "Export aligned CSV" })).toBeDisabled();
    expect(screen.getByText("Select the Spend (CNY) column to export aligned spend.")).toBeInTheDocument();
  });

  it("keeps the modal open and reports the backend error when export rejects", async () => {
    const user = userEvent.setup();
    onExport.mockRejectedValueOnce(new Error("official bill date range must match"));
    renderWithProviders(<EntityUsageExportModal {...baseProps} />);

    await user.click(screen.getByRole("button", { name: /Export CSV/i }));

    expect(onExport).toHaveBeenCalled();
    expect(downloadBlob).not.toHaveBeenCalled();
    expect(baseProps.onClose).not.toHaveBeenCalled();
  });
});
