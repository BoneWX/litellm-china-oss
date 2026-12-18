import { useState } from "react";
import { Wrench } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import type { AriaAccess } from "./operations";
import { getAriaToolCatalog, type AriaToolCatalogEntry, type AriaToolMode } from "./toolCatalog";

const MODE_LABEL: Readonly<Record<AriaToolMode, string>> = {
  read: "Read-only",
  write: "Needs approval",
  delete: "Delete with approval",
};

function displayOrder(tools: readonly AriaToolCatalogEntry[]): readonly AriaToolCatalogEntry[] {
  return tools.toSorted((left, right) => {
    if (left.origin !== right.origin) return left.origin === "custom" ? -1 : 1;
    return left.group.localeCompare(right.group) || left.name.localeCompare(right.name);
  });
}

export function AriaToolCatalog({ access }: { access: AriaAccess }) {
  if (access.mode !== "admin") return null;
  return <AdminAriaToolCatalog access={access} />;
}

function AdminAriaToolCatalog({ access }: { access: AriaAccess }) {
  const [open, setOpen] = useState(false);
  const tools = displayOrder(getAriaToolCatalog(access));
  const customCount = tools.filter(({ origin }) => origin === "custom").length;

  return (
    <>
      <Button
        variant="ghost"
        size="sm"
        onClick={() => setOpen(true)}
        aria-label="View Aria tools"
        className="text-muted-foreground"
      >
        <Wrench className="size-3.5" />
        Tools
        <Badge variant="outline">{tools.length}</Badge>
      </Button>
      <Dialog open={open} onOpenChange={setOpen}>
        <DialogContent
          showCloseButton
          aria-label="Aria tools"
          className="flex max-h-[min(48rem,calc(100dvh-2rem))] flex-col gap-0 overflow-hidden p-0 sm:max-w-3xl"
        >
          <DialogHeader className="border-b p-6 pr-14">
            <DialogTitle className="flex items-center gap-2 text-base">
              <Wrench className="size-4" />
              Aria tools
            </DialogTitle>
            <DialogDescription>
              Tools available to this administrator. {customCount} custom {customCount === 1 ? "tool is" : "tools are"}{" "}
              maintained in this repository.
            </DialogDescription>
          </DialogHeader>
          <div className="min-h-0 overflow-y-auto p-6">
            <ul aria-label="Available Aria tools" className="space-y-2">
              {tools.map((tool) => (
                <li key={tool.name} className="rounded-lg border p-3">
                  <div className="flex flex-wrap items-center gap-2">
                    <code className="mr-auto text-xs font-semibold">{tool.name}</code>
                    <Badge variant={tool.origin === "custom" ? "default" : "secondary"}>
                      {tool.origin === "custom" ? "Custom" : "Built-in"}
                    </Badge>
                    <Badge variant={tool.mode === "delete" ? "destructive" : "outline"}>{MODE_LABEL[tool.mode]}</Badge>
                  </div>
                  <p className="mt-2 text-xs text-muted-foreground">{tool.description}</p>
                  <p className="mt-2 text-[11px] text-muted-foreground">{tool.group}</p>
                </li>
              ))}
            </ul>
          </div>
        </DialogContent>
      </Dialog>
    </>
  );
}
