import type { DateRangePickerValue } from "@/components/shared/date_picker_types";
import type { Team } from "@/components/key_team_helpers/key_list";
import type {
  DailyActivityEntity,
  DailyActivityExportOptions,
  ExportColumn,
  ExportFormat,
  ExportType,
  OfficialBillAlignedExportRequest,
  OfficialBillProvider,
} from "@/components/UsagePage/dailyActivityApi";

export type { DailyActivityExportOptions, ExportColumn, ExportFormat, ExportType, OfficialBillProvider };
export type EntityType = DailyActivityEntity;

export interface EntityUsageExportModalProps {
  isOpen: boolean;
  onClose: () => void;
  entityType: EntityType;
  onExport: (exportType: ExportType, format: ExportFormat, options?: DailyActivityExportOptions) => Promise<Blob>;
  onOfficialBillExport?: (request: OfficialBillAlignedExportRequest) => Promise<Blob>;
  dateRange: DateRangePickerValue;
  selectedFilters?: readonly string[];
  customTitle?: string;
  teams?: Team[];
}
