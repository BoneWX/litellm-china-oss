import { useRef, useState } from "react";
import type { ParseKeys } from "i18next";
import { CircleHelp, Wrench } from "lucide-react";
import { useTranslation } from "react-i18next";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Tooltip, TooltipContent, TooltipProvider, TooltipTrigger } from "@/components/ui/tooltip";
import type { AriaAccess } from "./operations";
import {
  getAriaToolCatalog,
  type AriaToolCatalogEntry,
  type AriaToolGroup,
  type AriaToolMode,
  type AriaToolOrigin,
} from "./toolCatalog";

const MODE_KEY: Readonly<Record<AriaToolMode, ParseKeys>> = {
  read: "ariaTools.modes.read",
  write: "ariaTools.modes.write",
  delete: "ariaTools.modes.delete",
};

const ORIGIN_KEY: Readonly<Record<AriaToolOrigin, ParseKeys>> = {
  custom: "ariaTools.origins.custom",
  builtin: "ariaTools.origins.builtin",
};

function displayOrder(tools: readonly AriaToolCatalogEntry[]): readonly AriaToolCatalogEntry[] {
  return tools.toSorted((left, right) => {
    if (left.origin !== right.origin) return left.origin === "custom" ? -1 : 1;
    return left.group.localeCompare(right.group) || left.name.localeCompare(right.name);
  });
}

function toolCopyKey(name: string, field: "description" | "help"): ParseKeys {
  return `ariaTools.tools.${name}.${field}` as ParseKeys;
}

function groupKey(group: AriaToolGroup): ParseKeys {
  return `ariaTools.groups.${group}` as ParseKeys;
}

function ToolHelp({ label, hint }: { label: string; hint: string }) {
  return (
    <Tooltip>
      <TooltipTrigger
        render={
          <button
            type="button"
            aria-label={label}
            className="ml-1 inline-flex cursor-help items-center rounded-full text-muted-foreground transition-colors hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
          />
        }
      >
        <CircleHelp aria-hidden className="size-3.5" />
      </TooltipTrigger>
      <TooltipContent side="top" sideOffset={8} className="max-w-[22rem] whitespace-normal leading-5">
        {hint}
      </TooltipContent>
    </Tooltip>
  );
}

export function AriaToolCatalog({ access }: { access: AriaAccess }) {
  if (access.mode !== "admin") return null;
  return <AdminAriaToolCatalog access={access} />;
}

function AdminAriaToolCatalog({ access }: { access: AriaAccess }) {
  const { t } = useTranslation();
  const [open, setOpen] = useState(false);
  const titleRef = useRef<HTMLHeadingElement>(null);
  const tools = displayOrder(getAriaToolCatalog(access));
  const customCount = tools.filter(({ origin }) => origin === "custom").length;

  return (
    <>
      <Button
        variant="ghost"
        size="sm"
        onClick={() => setOpen(true)}
        aria-label={t("ariaTools.openLabel")}
        className="text-muted-foreground"
      >
        <Wrench className="size-3.5" />
        {t("ariaTools.trigger")}
        <Badge variant="outline">{tools.length}</Badge>
      </Button>
      <Dialog open={open} onOpenChange={setOpen}>
        <DialogContent
          showCloseButton
          aria-label={t("ariaTools.title")}
          initialFocus={titleRef}
          className="flex max-h-[min(48rem,calc(100dvh-2rem))] flex-col gap-0 overflow-hidden p-0 sm:max-w-3xl"
        >
          <DialogHeader className="border-b p-6 pr-14">
            <DialogTitle ref={titleRef} tabIndex={-1} className="flex items-center gap-2 text-base outline-none">
              <Wrench className="size-4" />
              {t("ariaTools.title")}
            </DialogTitle>
            <DialogDescription>{t("ariaTools.description", { count: customCount })}</DialogDescription>
          </DialogHeader>
          <div className="min-h-0 overflow-y-auto p-6">
            <TooltipProvider delay={150}>
              <ul aria-label={t("ariaTools.listLabel")} className="space-y-2">
                {tools.map((tool) => (
                  <li key={tool.name} className="rounded-lg border p-3">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="mr-auto flex items-center">
                        <code className="text-xs font-semibold">{tool.name}</code>
                        <ToolHelp
                          label={t("ariaTools.helpLabel", { tool: tool.name })}
                          hint={t(toolCopyKey(tool.name, "help"), { defaultValue: tool.description })}
                        />
                      </span>
                      <Badge variant={tool.origin === "custom" ? "default" : "secondary"}>
                        {t(ORIGIN_KEY[tool.origin])}
                      </Badge>
                      <Badge variant={tool.mode === "delete" ? "destructive" : "outline"}>
                        {t(MODE_KEY[tool.mode])}
                      </Badge>
                    </div>
                    <p className="mt-2 text-xs text-muted-foreground">
                      {t(toolCopyKey(tool.name, "description"), { defaultValue: tool.description })}
                    </p>
                    <p className="mt-2 text-[11px] text-muted-foreground">{t(groupKey(tool.group))}</p>
                  </li>
                ))}
              </ul>
            </TooltipProvider>
          </div>
        </DialogContent>
      </Dialog>
    </>
  );
}
