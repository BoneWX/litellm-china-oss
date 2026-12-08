import { Loader2 } from "lucide-react";
import React, { useState } from "react";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { RadioGroup, RadioGroupItem } from "@/components/ui/radio-group";
import { toast } from "@/lib/toast";
import ExportColumnSelector from "./ExportColumnSelector";
import { FULL_DETAIL_COLUMNS } from "./exportColumns";
import ExportFormatSelector from "./ExportFormatSelector";
import ExportSummary from "./ExportSummary";
import ExportTypeSelector from "./ExportTypeSelector";
import SpendSourceSelector, { type SpendSource } from "./SpendSourceSelector";
import type {
  EntityUsageExportModalProps,
  ExportColumn,
  ExportFormat,
  ExportType,
  OfficialBillProvider,
} from "./types";
import { downloadBlob, exportFilename, officialBillExportFilename } from "./utils";

const MAX_BILL_BYTES = 10 * 1024 * 1024;
const BILL_EXTENSIONS: Record<OfficialBillProvider, string> = {
  deepseek: ".csv",
  zhipu: ".xlsx",
};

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
  const [provider, setProvider] = useState<OfficialBillProvider>("deepseek");
  const [billFile, setBillFile] = useState<File | null>(null);
  const [spendDecimals, setSpendDecimals] = useState(2);
  const [omitZeroSpend, setOmitZeroSpend] = useState(false);
  const [columns, setColumns] = useState<readonly ExportColumn[]>(FULL_DETAIL_COLUMNS);
  const [isExporting, setIsExporting] = useState(false);

  const entityLabel = entityType.charAt(0).toUpperCase() + entityType.slice(1);
  const modalTitle = customTitle || `Export ${entityLabel} Usage`;
  const isOfficial = spendSource === "official_bill_aligned";
  const hasSpendColumn = columns.includes("spend");
  const hasOfficialRequirements = Boolean(billFile && onOfficialBillExport && columns.length > 0);
  const canExport = isOfficial ? hasOfficialRequirements && hasSpendColumn : Boolean(columns.length > 0);
  const exportButtonLabel = isOfficial ? "Export aligned CSV" : `Export ${exportFormat.toUpperCase()}`;
  const exportOptions = { spendDecimals, omitZeroSpend, columns };
  const closeModal = () => {
    setBillFile(null);
    setSpendSource("gateway");
    setProvider("deepseek");
    setOmitZeroSpend(false);
    setExportFormat("csv");
    onClose();
  };

  const changeSpendSource = (next: SpendSource) => {
    setSpendSource(next);
    setOmitZeroSpend(next === "official_bill_aligned");
    if (next === "official_bill_aligned") setExportFormat("csv");
  };

  const changeProvider = (next: OfficialBillProvider) => {
    setProvider(next);
    setBillFile(null);
  };

  const changeBillFile = (file: File | null) => {
    if (!file) {
      setBillFile(null);
      return;
    }
    if (!file.name.toLowerCase().endsWith(BILL_EXTENSIONS[provider])) {
      setBillFile(null);
      toast.error(`Select a ${BILL_EXTENSIONS[provider]} file for ${provider === "deepseek" ? "DeepSeek" : "Zhipu"}`);
      return;
    }
    if (file.size > MAX_BILL_BYTES) {
      setBillFile(null);
      toast.error("The official bill file must be 10 MB or smaller");
      return;
    }
    setBillFile(file);
  };

  const handleExport = async () => {
    if (!canExport) return;
    setIsExporting(true);
    try {
      if (isOfficial && billFile && onOfficialBillExport) {
        const officialRequest = {
          exportType,
          provider,
          file: billFile,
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
              <div>
                <label className="mb-2 block text-sm font-medium text-foreground">Billing provider</label>
                <RadioGroup value={provider} onValueChange={(next) => changeProvider(next as OfficialBillProvider)}>
                  <div className="flex gap-6">
                    <label className="flex items-center gap-2 text-sm">
                      <RadioGroupItem value="deepseek" />
                      DeepSeek
                    </label>
                    <label className="flex items-center gap-2 text-sm">
                      <RadioGroupItem value="zhipu" />
                      Zhipu
                    </label>
                  </div>
                </RadioGroup>
              </div>
              <div>
                <label htmlFor="official-bill-file" className="mb-2 block text-sm font-medium text-foreground">
                  Official bill file
                </label>
                <input
                  id="official-bill-file"
                  type="file"
                  accept={BILL_EXTENSIONS[provider]}
                  className="block w-full text-sm text-muted-foreground file:mr-3 file:rounded-md file:border-0 file:bg-secondary file:px-3 file:py-2 file:text-sm file:font-medium file:text-secondary-foreground"
                  onChange={(event) => changeBillFile(event.target.files?.[0] ?? null)}
                />
                <p className="mt-1 text-xs text-muted-foreground">
                  The file is used only for this export and is not stored.
                </p>
              </div>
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
