"use client";

import { useQuery } from "@tanstack/react-query";
import { AlertTriangle, CheckCircle2, CircleHelp, FileSearch, ShieldAlert, XCircle } from "lucide-react";
import Link from "next/link";
import { useMemo, useState } from "react";
import { useTranslation } from "react-i18next";

import useAuthorized from "@/app/(dashboard)/hooks/useAuthorized";
import useCan from "@/app/(dashboard)/hooks/useCan";
import { MetricCard } from "@/components/GuardrailsMonitor/MetricCard";
import {
  formatDate,
  getCodeAuditOverview,
  getCodeAuditRuns,
  getGuardrailsList,
  type CodeAuditRun,
} from "@/components/networking";
import type { Guardrail } from "@/components/guardrails/types";
import { LogDetailsDrawer } from "@/components/logs/detail";
import type { LogEntry } from "@/components/logs/types";
import AdvancedDatePicker from "@/components/shared/advanced_date_picker";
import type { DateRangePickerValue } from "@/components/shared/date_picker_types";
import { AdminOnlyNotice } from "@/components/shared/AdminOnlyNotice";
import { Page } from "@/components/shared/Page";
import { PageHeader, PageHeaderControls, PageHeaderDescription, PageHeaderTitle } from "@/components/shared/PageHeader";
import { Button } from "@/components/ui/button";
import { UiLoadingSpinner } from "@/components/ui/ui-loading-spinner";
import { SimpleTooltip } from "@/components/ui/tooltip";
import { uiHref } from "@/utils/uiHref";
import { CodeAuditDetailsDrawer } from "./CodeAuditDetailsDrawer";

type AuditAction = "all" | "flagged" | "blocked" | "passed";

const isCodeAuditGuardrail = (guardrail: Guardrail): boolean =>
  guardrail.litellm_params.guardrail === "code_audit" ||
  (guardrail.litellm_params.guardrail === "custom_code" &&
    (guardrail.guardrail_name ?? "").toLowerCase().includes("code-audit"));

const actionStyle: Record<
  CodeAuditRun["audit_status"],
  { icon: typeof CheckCircle2; className: string; iconClassName: string }
> = {
  flagged: {
    icon: AlertTriangle,
    className: "border-warning/20 bg-warning/10 text-warning",
    iconClassName: "text-warning",
  },
  blocked: {
    icon: XCircle,
    className: "border-destructive/20 bg-destructive/10 text-destructive",
    iconClassName: "text-destructive",
  },
  passed: {
    icon: CheckCircle2,
    className: "border-success/20 bg-success/10 text-success",
    iconClassName: "text-success",
  },
  failed: {
    icon: XCircle,
    className: "border-destructive/20 bg-destructive/10 text-destructive",
    iconClassName: "text-destructive",
  },
  not_run: {
    icon: ShieldAlert,
    className: "border-border bg-muted text-muted-foreground",
    iconClassName: "text-muted-foreground",
  },
};

const AUDIT_RULES = [
  "dynamicCodeExecution",
  "shellExecution",
  "unsafeDeserialization",
  "tlsVerificationDisabled",
  "possibleSqlInjection",
] as const;

const defaultDateRange = (): DateRangePickerValue => {
  const to = new Date();
  const from = new Date();
  from.setDate(from.getDate() - 7);
  return { from, to };
};

export default function CodeAuditPage() {
  const { t } = useTranslation();
  const { accessToken } = useAuthorized();
  const canViewGuardrailUsage = useCan("viewGuardrailUsage");
  const [selectedGuardrailId, setSelectedGuardrailId] = useState<string | null>(null);
  const [activeAction, setActiveAction] = useState<AuditAction>("all");
  const [selectedRun, setSelectedRun] = useState<CodeAuditRun | null>(null);
  const [auditDrawerOpen, setAuditDrawerOpen] = useState(false);
  const [originalLogEntry, setOriginalLogEntry] = useState<LogEntry | null>(null);
  const [originalDrawerOpen, setOriginalDrawerOpen] = useState(false);
  const [dateValue, setDateValue] = useState<DateRangePickerValue>(defaultDateRange);

  const startDate = dateValue.from ? formatDate(dateValue.from) : "";
  const endDate = dateValue.to ? formatDate(dateValue.to) : "";

  const guardrailsQuery = useQuery({
    queryKey: ["codeAuditGuardrails", accessToken],
    queryFn: () => getGuardrailsList(accessToken as string),
    enabled: Boolean(accessToken && canViewGuardrailUsage),
  });

  const codeAuditGuardrails = useMemo(
    () => ((guardrailsQuery.data?.guardrails ?? []) as Guardrail[]).filter(isCodeAuditGuardrail),
    [guardrailsQuery.data],
  );
  const activeGuardrail =
    codeAuditGuardrails.find((guardrail) => guardrail.guardrail_id === selectedGuardrailId) ??
    codeAuditGuardrails[0] ??
    null;

  const overviewQuery = useQuery({
    queryKey: ["codeAuditOverview", activeGuardrail?.guardrail_name, startDate, endDate],
    queryFn: async () =>
      getCodeAuditOverview(accessToken as string, {
        guardrailName: activeGuardrail?.guardrail_name,
        startDate,
        endDate,
      }),
    enabled: Boolean(accessToken && activeGuardrail?.guardrail_name),
  });

  const runsQuery = useQuery({
    queryKey: ["codeAuditRuns", activeGuardrail?.guardrail_name, startDate, endDate, activeAction],
    queryFn: async () =>
      getCodeAuditRuns(accessToken as string, {
        guardrailName: activeGuardrail?.guardrail_name,
        auditStatus: activeAction === "all" ? undefined : activeAction,
        page: 1,
        pageSize: 100,
        startDate,
        endDate,
      }),
    enabled: Boolean(accessToken && activeGuardrail?.guardrail_name),
  });

  const runs = useMemo(() => runsQuery.data?.runs ?? [], [runsQuery.data]);
  const counts = overviewQuery.data ?? {
    total_runs: 0,
    flagged_runs: 0,
    blocked_runs: 0,
    passed_runs: 0,
  };
  const visibleLogs = runs;

  const openOriginalLog = (log: LogEntry) => {
    setAuditDrawerOpen(false);
    setOriginalLogEntry(log);
    setOriginalDrawerOpen(true);
  };

  if (!canViewGuardrailUsage) {
    return <AdminOnlyNotice pageTitle={t("codeAudit.title")} />;
  }

  const isLoading = guardrailsQuery.isLoading || overviewQuery.isLoading;
  const hasGuardrails = codeAuditGuardrails.length > 0;

  return (
    <Page className="h-full overflow-y-auto">
      <div className="mx-auto w-full max-w-7xl p-6">
        <PageHeader>
          <PageHeaderTitle>
            <FileSearch />
            {t("codeAudit.title")}
            <SimpleTooltip
              width="500px"
              content={
                <div className="space-y-2">
                  <p className="font-semibold">{t("codeAudit.rules.title")}</p>
                  <ul className="list-disc space-y-1 pl-4">
                    {AUDIT_RULES.map((rule) => (
                      <li key={rule}>{t(`codeAudit.rules.items.${rule}`)}</li>
                    ))}
                  </ul>
                  <p className="opacity-80">{t("codeAudit.rules.note")}</p>
                </div>
              }
            >
              <CircleHelp aria-label={t("codeAudit.rules.help")} className="size-4 text-muted-foreground" />
            </SimpleTooltip>
          </PageHeaderTitle>
          <PageHeaderDescription>{t("codeAudit.description")}</PageHeaderDescription>
          <PageHeaderControls>
            {hasGuardrails && (
              <label className="flex items-center gap-2 text-xs font-medium text-muted-foreground">
                {t("codeAudit.guardrail")}
                <select
                  aria-label={t("codeAudit.guardrail")}
                  value={activeGuardrail?.guardrail_id ?? ""}
                  onChange={(event) => setSelectedGuardrailId(event.target.value)}
                  className="h-9 min-w-36 rounded-md border border-border bg-background px-3 text-sm font-normal text-foreground"
                >
                  {codeAuditGuardrails.map((guardrail: Guardrail) => (
                    <option key={guardrail.guardrail_id} value={guardrail.guardrail_id}>
                      {guardrail.guardrail_name ?? guardrail.guardrail_id}
                    </option>
                  ))}
                </select>
              </label>
            )}
            <AdvancedDatePicker value={dateValue} onValueChange={setDateValue} label="" showTimeRange={false} />
          </PageHeaderControls>
        </PageHeader>

        {isLoading ? (
          <div className="flex min-h-64 items-center justify-center" role="status" aria-busy="true">
            <UiLoadingSpinner className="size-8" />
          </div>
        ) : !hasGuardrails ? (
          <div className="mt-8 rounded-lg border border-border bg-card p-8 text-center">
            <ShieldAlert className="mx-auto size-8 text-muted-foreground" />
            <h2 className="mt-3 text-lg font-semibold text-foreground">{t("codeAudit.emptyTitle")}</h2>
            <p className="mt-1 text-sm text-muted-foreground">{t("codeAudit.emptyDescription")}</p>
            <Button className="mt-4" render={<Link href={uiHref("guardrails")} />}>
              {t("codeAudit.configure")}
            </Button>
          </div>
        ) : (
          <>
            <div className="mt-6 grid gap-4 md:grid-cols-4">
              <MetricCard label={t("codeAudit.metrics.scanned")} value={counts.total_runs} />
              <MetricCard
                label={t("codeAudit.metrics.flagged")}
                value={counts.flagged_runs}
                valueColor="text-warning"
                icon={<AlertTriangle />}
              />
              <MetricCard
                label={t("codeAudit.metrics.blocked")}
                value={counts.blocked_runs}
                valueColor="text-destructive"
                icon={<XCircle />}
              />
              <MetricCard
                label={t("codeAudit.metrics.passed")}
                value={counts.passed_runs}
                valueColor="text-success"
                icon={<CheckCircle2 />}
              />
            </div>

            <div className="mt-6 rounded-lg border border-border bg-card">
              <div className="flex flex-wrap items-center justify-between gap-3 border-b border-border p-4">
                <div>
                  <h2 className="text-base font-semibold text-foreground">{t("codeAudit.findings")}</h2>
                  <p className="text-xs text-muted-foreground">{t("codeAudit.recentCount", { count: runs.length })}</p>
                </div>
                <div className="flex gap-1">
                  {(["all", "flagged", "blocked", "passed"] as const).map((action) => (
                    <Button
                      key={action}
                      size="sm"
                      variant={activeAction === action ? "default" : "outline"}
                      onClick={() => setActiveAction(action)}
                    >
                      {t(`codeAudit.actions.${action}`)}
                    </Button>
                  ))}
                </div>
              </div>

              {runsQuery.isLoading ? (
                <div className="flex min-h-32 items-center justify-center" role="status" aria-busy="true">
                  <UiLoadingSpinner className="size-6" />
                </div>
              ) : runsQuery.isError ? (
                <p className="p-6 text-sm text-destructive">{t("codeAudit.loadFailed")}</p>
              ) : visibleLogs.length === 0 ? (
                <p className="p-8 text-center text-sm text-muted-foreground">{t("codeAudit.noFindings")}</p>
              ) : (
                <div className="divide-y divide-border">
                  {visibleLogs.map((run) => {
                    const style = actionStyle[run.audit_status];
                    const Icon = style.icon;
                    return (
                      <button
                        key={run.request_id}
                        type="button"
                        className="flex w-full items-start gap-3 px-4 py-3 text-left hover:bg-accent"
                        onClick={() => {
                          setSelectedRun(run);
                          setAuditDrawerOpen(true);
                        }}
                      >
                        <Icon className={`mt-0.5 size-4 shrink-0 ${style.iconClassName}`} />
                        <div className="min-w-0 flex-1">
                          <div className="flex flex-wrap items-center gap-2">
                            <span className={`rounded-sm border px-2 py-0.5 text-xs font-medium ${style.className}`}>
                              {t(`codeAudit.actions.${run.audit_status}`, {
                                defaultValue: run.audit_status,
                              })}
                            </span>
                            <span className="text-xs text-muted-foreground">
                              {new Date(run.timestamp).toLocaleString()}
                            </span>
                            {run.model && <span className="text-xs text-muted-foreground">{run.model}</span>}
                            {run.finding_count > 0 && (
                              <span className="text-xs text-muted-foreground">
                                {t("codeAudit.findingCount", { count: run.finding_count })}
                              </span>
                            )}
                          </div>
                          <p className="mt-1 truncate text-sm text-foreground">{run.primary_rule_id ?? "—"}</p>
                          <p className="mt-1 truncate text-xs text-muted-foreground">
                            {run.primary_severity ? `${run.primary_severity} · ${run.request_id}` : run.request_id}
                          </p>
                        </div>
                      </button>
                    );
                  })}
                </div>
              )}
            </div>
          </>
        )}
      </div>

      <CodeAuditDetailsDrawer
        open={auditDrawerOpen}
        run={selectedRun}
        accessToken={accessToken as string}
        startDate={startDate}
        endDate={endDate}
        onClose={() => {
          setAuditDrawerOpen(false);
          setSelectedRun(null);
        }}
        onOpenOriginalLog={openOriginalLog}
      />

      <LogDetailsDrawer
        open={originalDrawerOpen}
        onClose={() => {
          setOriginalDrawerOpen(false);
          setOriginalLogEntry(null);
        }}
        logEntry={originalLogEntry}
        accessToken={accessToken}
        allLogs={originalLogEntry ? [originalLogEntry] : []}
        startTime={`${startDate} 00:00:00`}
      />
    </Page>
  );
}
