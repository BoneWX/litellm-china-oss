import { Button } from "@/components/ui/button";
import React from "react";
import { FINANCE_DEFAULT_COLUMNS, FULL_DETAIL_COLUMNS, EXPORT_COLUMN_OPTIONS } from "./exportColumns";
import type { ExportColumn } from "./types";

interface ExportColumnSelectorProps {
  value: readonly ExportColumn[];
  onChange: (value: readonly ExportColumn[]) => void;
}

const sameColumns = (left: readonly ExportColumn[], right: readonly ExportColumn[]): boolean =>
  left.length === right.length && left.every((column, index) => column === right[index]);

const ExportColumnSelector: React.FC<ExportColumnSelectorProps> = ({ value, onChange }) => {
  const toggleColumn = (column: ExportColumn) => {
    onChange(value.includes(column) ? value.filter((item) => item !== column) : [...value, column]);
  };

  return (
    <div>
      <div className="mb-2 flex items-center justify-between gap-2">
        <label className="text-sm font-medium text-foreground">Export columns</label>
        <div className="flex gap-2">
          <Button
            type="button"
            variant={sameColumns(value, FINANCE_DEFAULT_COLUMNS) ? "secondary" : "outline"}
            size="sm"
            onClick={() => onChange(FINANCE_DEFAULT_COLUMNS)}
          >
            Finance default
          </Button>
          <Button
            type="button"
            variant={sameColumns(value, FULL_DETAIL_COLUMNS) ? "secondary" : "outline"}
            size="sm"
            onClick={() => onChange(FULL_DETAIL_COLUMNS)}
          >
            Full detail
          </Button>
        </div>
      </div>
      <div className="grid max-h-52 grid-cols-2 gap-x-4 gap-y-2 overflow-y-auto rounded-lg border border-border p-3">
        {EXPORT_COLUMN_OPTIONS.map((column) => (
          <label key={column.value} className="flex items-center gap-2 text-sm">
            <input
              type="checkbox"
              className="size-4 rounded border-border"
              checked={value.includes(column.value)}
              onChange={() => toggleColumn(column.value)}
            />
            {column.label}
          </label>
        ))}
      </div>
    </div>
  );
};

export default ExportColumnSelector;
