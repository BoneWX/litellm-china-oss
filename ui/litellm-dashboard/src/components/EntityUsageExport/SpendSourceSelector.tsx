import { RadioGroup, RadioGroupItem } from "@/components/ui/radio-group";
import React from "react";

export type SpendSource = "gateway" | "official_bill_aligned";

interface SpendSourceSelectorProps {
  value: SpendSource;
  onChange: (value: SpendSource) => void;
}

const SpendSourceSelector: React.FC<SpendSourceSelectorProps> = ({ value, onChange }) => (
  <div>
    <label className="mb-2 block text-sm font-medium text-foreground">Spend source</label>
    <RadioGroup value={value} onValueChange={(next) => onChange(next as SpendSource)} className="gap-2">
      <label className="flex cursor-pointer items-start rounded-lg border border-border p-3 transition-colors hover:bg-accent">
        <RadioGroupItem value="gateway" className="mt-0.5" />
        <div className="ml-3">
          <div className="text-sm font-medium">Gateway estimate</div>
          <div className="mt-0.5 text-xs text-muted-foreground">Use recorded LiteLLM gateway spend</div>
        </div>
      </label>
      <label className="flex cursor-pointer items-start rounded-lg border border-border p-3 transition-colors hover:bg-accent">
        <RadioGroupItem value="official_bill_aligned" className="mt-0.5" />
        <div className="ml-3">
          <div className="text-sm font-medium">Official bill aligned</div>
          <div className="mt-0.5 text-xs text-muted-foreground">Align spend to both uploaded provider bills</div>
        </div>
      </label>
    </RadioGroup>
  </div>
);

export default SpendSourceSelector;
