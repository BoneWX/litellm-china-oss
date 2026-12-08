import { Loader2 } from "lucide-react";
import React, { useState } from "react";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { toast } from "@/lib/toast";
import ExportColumnSelector from "./ExportColumnSelector";
import { FULL_DETAIL_COLUMNS } from "./exportColumns";
import ExportFormatSelector from "./ExportFormatSelector";
import ExportSummary from "./ExportSummary";
import ExportTypeSelector from "./ExportTypeSelector";
import SpendSourceSelector, { type SpendSource } from "./SpendSourceSelector";
import type { EntityUsageExportModalProps, ExportColumn, ExportFormat, ExportType } from "./types";
import { downloadBlob, exportFilename, officialBillExportFilename } from "./utils";

const MAX_BILL_BYTES = 10 * 1024 * 1024;
type BillKind = "deepseek" | "zhipu";

const EntityUsageExportModal: React.FC<EntityUsageExportModalProps> = ({
  isOpen,
  onClose,
  entityType,
  onExport,
  onOfficialBillExport,
  dateRange,
  selectedFilters = [],
  customTitle,
}) => {
  const [exportFormat, setExportFormat] = useState<ExportFormat>("csv");
  const [exportType, setExportType] = useState<ExportType>("daily");
  const [spendSource, setSpendSource] = useState<SpendSource>("gateway");
  const [deepseekBillFile, setDeepseekBillFile] = useState<File | null>(null);
  const [zhipuBillFile, setZhipuBillFile] = useState<File | null>(null);
  const [spendDecimals, setSpendDecimals] = useState(2);
  const [omitZeroSpend, setOmitZeroSpend] = useState(false);
  const [columns, setColumns] = useState<readonly ExportColumn[]>(FULL_DETAIL_COLUMNS);
  const [isExporting, setIsExporting] = useState(false);

  const entityLabel = entityType.charAt(0).toUpperCase() + entityType.slice(1);
  const modalTitle = customTitle || `Export ${entityLabel} Usage`;
  const isOfficial = spendSource === "official_bill_aligned";
  const hasSpendColumn = columns.includes("spend");
  const officialFiles =
    deepseekBillFile && zhipuBillFile ? { deepseekFile: deepseekBillFile, zhipuFile: zhipuBillFile } : null;
  const hasOfficialRequirements = Boolean(officialFiles && onOfficialBillExport && columns.length > 0);
  const canExport = isOfficial ? hasOfficialRequirements && hasSpendColumn : Boolean(columns.length > 0);
  const exportButtonLabel = isOfficial ? "Export aligned XLSX" : `Export ${exportFormat.toUpperCase()}`;
  const exportOptions = { spendDecimals, omitZeroSpend, columns };
  const closeModal = () => {
    setDeepseekBillFile(null);
    setZhipuBillFile(null);
    setSpendSource("gateway");
    setOmitZeroSpend(false);
    setExportFormat("csv");
    onClose();
  };

  const changeSpendSource = (next: SpendSource) => {
    setSpendSource(next);
    setOmitZeroSpend(next === "official_bill_aligned");
  };

  const changeBillFile = (kind: BillKind, file: File | null) => {
    const setFile = kind === "deepseek" ? setDeepseekBillFile : setZhipuBillFile;
    const extension = kind === "deepseek" ? ".csv" : ".xlsx";
    const provider = kind === "deepseek" ? "DeepSeek" : "Zhipu";
    if (!file) {
      setFile(null);
      return;
    }
    if (!file.name.toLowerCase().endsWith(extension)) {
      setFile(null);
      toast.error(`Select a ${extension} file for ${provider}`);
      return;
    }
    if (file.size > MAX_BILL_BYTES) {
      setFile(null);
      toast.error("The official bill file must be 10 MB or smaller");
      return;
    }
    setFile(file);
  };

  const handleExport = async () => {
    if (!canExport) return;
    setIsExporting(true);
    try {
      if (isOfficial && officialFiles && onOfficialBillExport) {
        const officialRequest = {
          exportType,
          ...officialFiles,
          ...exportOptions,
        };
        const blob = await onOfficialBillExport(officialRequest);
        downloadBlob(blob, officialBillExportFilename(entityType, exportType, dateRange));
        toast.success(`${entityLabel} official bill aligned export completed`);
      } else {
        const blob = await onExport(exportType, exportFormat, exportFormat === "csv" ? exportOptions : undefined);
        downloadBlob(blob, exportFilename(entityType, exportType, exportFormat, dateRange));
        toast.success(`${entityLabel} usage data exported successfully as ${exportFormat.toUpperCase()}`);
      }
      closeModal();
    } catch (error) {
      console.error("Error exporting data:", error);
      toast.fromError(error);
    } finally {
      setIsExporting(false);
    }
  };

  return (
    <Dialog
      open={isOpen}
      onOpenChange={(open) => {
        if (!open) closeModal();
      }}
    >
      <DialogContent className="max-h-[90vh] overflow-y-auto sm:max-w-[680px]">
        <DialogHeader>
          <DialogTitle className="text-base font-semibold">{modalTitle}</DialogTitle>
        </DialogHeader>
        <div className="space-y-5 py-2">
          <ExportSummary dateRange={dateRange} selectedFilters={selectedFilters} />
          <ExportTypeSelector value={exportType} onChange={setExportType} entityType={entityType} />
          <SpendSourceSelector value={spendSource} onChange={changeSpendSource} />
          {isOfficial ? (
            <div className="space-y-4 rounded-xl border border-border p-4">
              <p className="text-sm text-muted-foreground">
                Upload both provider bills to generate one merged XLSX export.
              </p>
              <div className="grid gap-4 sm:grid-cols-2">
                <div>
                  <label htmlFor="deepseek-bill-file" className="mb-2 block text-sm font-medium text-foreground">
                    DeepSeek bill CSV
                  </label>
                  <input
                    id="deepseek-bill-file"
                    type="file"
                    accept=".csv"
                    className="block w-full text-sm text-muted-foreground file:mr-3 file:rounded-md file:border-0 file:bg-secondary file:px-3 file:py-2 file:text-sm file:font-medium file:text-secondary-foreground"
                    onChange={(event) => changeBillFile("deepseek", event.target.files?.[0] ?? null)}
                  />
                </div>
                <div>
                  <label htmlFor="zhipu-bill-file" className="mb-2 block text-sm font-medium text-foreground">
                    Zhipu bill XLSX
                  </label>
                  <input
                    id="zhipu-bill-file"
                    type="file"
                    accept=".xlsx"
                    className="block w-full text-sm text-muted-foreground file:mr-3 file:rounded-md file:border-0 file:bg-secondary file:px-3 file:py-2 file:text-sm file:font-medium file:text-secondary-foreground"
                    onChange={(event) => changeBillFile("zhipu", event.target.files?.[0] ?? null)}
                  />
                </div>
              </div>
              <p className="text-xs text-muted-foreground">
                The files are used only for this export and are not stored.
              </p>
              {!hasSpendColumn && (
                <p className="text-sm text-destructive">Select the Spend (CNY) column to export aligned spend.</p>
              )}
              {!onOfficialBillExport && (
                <p className="text-sm text-destructive">Official bill aligned export is unavailable on this page.</p>
              )}
            </div>
          ) : (
            <ExportFormatSelector value={exportFormat} onChange={setExportFormat} />
          )}
          <div className="grid grid-cols-2 gap-4">
            <div>
              <label htmlFor="spend-decimals" className="mb-2 block text-sm font-medium text-foreground">
                Spend decimal places
              </label>
              <select
                id="spend-decimals"
                className="h-9 w-full rounded-md border border-input bg-background px-3 text-sm"
                value={spendDecimals}
                onChange={(event) => setSpendDecimals(Number(event.target.value))}
              >
                {Array.from({ length: 7 }, (_, decimals) => (
                  <option key={decimals} value={decimals}>
                    {decimals}
                  </option>
                ))}
              </select>
            </div>
            <label className="flex items-end gap-2 pb-2 text-sm">
              <input
                type="checkbox"
                className="size-4 rounded border-border"
                checked={omitZeroSpend}
                onChange={(event) => setOmitZeroSpend(event.target.checked)}
              />
              Omit zero spend rows
            </label>
          </div>
          <ExportColumnSelector value={columns} onChange={setColumns} />
          <div className="flex items-center justify-end gap-2 border-t pt-4">
            <Button variant="outline" onClick={closeModal} disabled={isExporting}>
              Cancel
            </Button>
            <Button onClick={handleExport} disabled={isExporting || !canExport}>
              {isExporting && <Loader2 className="animate-spin" />}
              {isExporting ? "Exporting..." : exportButtonLabel}
            </Button>
          </div>
        </div>
      </DialogContent>
    </Dialog>
  );
};

export default EntityUsageExportModal;
