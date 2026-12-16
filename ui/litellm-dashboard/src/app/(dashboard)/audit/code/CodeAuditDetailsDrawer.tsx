"use client";

import { useQuery } from "@tanstack/react-query";
import {
  AlertTriangle,
  CheckCircle2,
  Clock3,
  ExternalLink,
  FileSearch,
  Loader2,
  ShieldAlert,
  UserRound,
  XCircle,
} from "lucide-react";
import { useState } from "react";
import { useTranslation } from "react-i18next";

import type { LogEntry } from "@/components/logs/types";
import {
  getCodeAuditRunDetail,
  uiSpendLogsCall,
  type CodeAuditFinding,
  type CodeAuditMatchEvidence,
  type CodeAuditRun,
  type CodeAuditRunDetail,
} from "@/components/networking";
import { Button } from "@/components/ui/button";
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from "@/components/ui/sheet";
import { UiLoadingSpinner } from "@/components/ui/ui-loading-spinner";

interface CodeAuditDetailsDrawerProps {
  open: boolean;
  run: CodeAuditRun | null;
  accessToken: string;
  startDate: string;
  endDate: string;
  onClose: () => void;
  onOpenOriginalLog: (log: LogEntry) => void;
}

const statusStyle = {
  passed: {
    icon: CheckCircle2,
    className: "border-success/20 bg-success/10 text-success",
  },
  flagged: {
    icon: AlertTriangle,
    className: "border-warning/20 bg-warning/10 text-warning",
  },
  blocked: {
    icon: XCircle,
    className: "border-destructive/20 bg-destructive/10 text-destructive",
  },
  failed: {
    icon: ShieldAlert,
    className: "border-destructive/20 bg-destructive/10 text-destructive",
  },
  not_run: {
    icon: ShieldAlert,
    className: "border-border bg-muted text-muted-foreground",
  },
} satisfies Record<CodeAuditRun["audit_status"], { icon: typeof CheckCircle2; className: string }>;

function severityClass(severity: string): string {
  if (severity === "high") return "border-destructive/20 bg-destructive/10 text-destructive";
  if (severity === "medium") return "border-warning/20 bg-warning/10 text-warning";
  return "border-border bg-muted text-muted-foreground";
}

function EvidenceExcerpt({ match }: { match: CodeAuditMatchEvidence }) {
  const matchIndex = match.excerpt.indexOf(match.matched_text);
  if (matchIndex < 0) {
    return <>{match.excerpt}</>;
  }

  return (
    <>
      {match.excerpt.slice(0, matchIndex)}
      <mark className="rounded-sm bg-warning/25 px-0.5 text-foreground">{match.matched_text}</mark>
      {match.excerpt.slice(matchIndex + match.matched_text.length)}
    </>
  );
}

function FindingRow({ finding }: { finding: CodeAuditFinding }) {
  const { t } = useTranslation();
  const evidence = finding.evidence;
  const matches = evidence?.matches ?? [];
  const visibleMatches = matches.slice(0, 3);
  const occurrenceCount = evidence?.occurrence_count ?? matches.length;

  return (
    <div className="rounded-lg border border-border p-3">
      <div className="flex flex-wrap items-center gap-2">
        <span className={`rounded-sm border px-2 py-0.5 text-xs font-medium ${severityClass(finding.severity)}`}>
          {finding.severity}
        </span>
        <span className="font-mono text-sm text-foreground">{finding.rule_id}</span>
      </div>
      {finding.message && <p className="mt-2 text-sm text-foreground">{finding.message}</p>}
      <div className="mt-2 grid gap-1 text-xs text-muted-foreground sm:grid-cols-2">
        <span>{finding.category}</span>
        <span className="font-mono">{finding.location || "—"}</span>
      </div>
      {visibleMatches.length > 0 && (
        <div className="mt-3 space-y-2">
          {occurrenceCount > 1 && (
            <div className="text-xs text-muted-foreground">
              {t("codeAudit.details.evidence.occurrenceCount", { count: occurrenceCount })}
            </div>
          )}
          {visibleMatches.map((match, index) => (
            <div key={`${match.start}:${match.end}:${index}`} className="rounded-md bg-muted/60 p-2">
              <div className="mb-1 font-mono text-[11px] text-muted-foreground">
                {t("codeAudit.details.evidence.position", {
                  line: match.line,
                  column: match.column,
                })}
              </div>
              <pre className="m-0 overflow-x-auto whitespace-pre-wrap break-all text-xs text-foreground">
                <code>
                  <EvidenceExcerpt match={match} />
                </code>
              </pre>
            </div>
          ))}
          {occurrenceCount > visibleMatches.length && (
            <div className="text-xs text-muted-foreground">
              {t("codeAudit.details.evidence.more", {
                count: occurrenceCount - visibleMatches.length,
              })}
            </div>
          )}
        </div>
      )}
    </div>
  );
}

function FindingsContent({
  isLoading,
  isError,
  findings,
}: {
  isLoading: boolean;
  isError: boolean;
  findings: CodeAuditFinding[];
}) {
  const { t } = useTranslation();
  if (isLoading) {
    return (
      <div className="flex justify-center py-8">
        <UiLoadingSpinner className="size-6 text-muted-foreground" />
      </div>
    );
  }
  if (isError) {
    return (
      <p className="rounded-lg border border-destructive/20 bg-destructive/10 p-3 text-sm text-destructive">
        {t("codeAudit.details.loadFailed")}
      </p>
    );
  }
  if (findings.length === 0) {
    return (
      <p className="rounded-lg border border-border bg-card p-4 text-sm text-muted-foreground">
        {t("codeAudit.details.noFindings")}
      </p>
    );
  }
  return (
    <div className="space-y-2">
      {findings.map((finding) => (
        <FindingRow key={finding.finding_id} finding={finding} />
      ))}
    </div>
  );
}

function DetailItem({ label, value, mono = false }: { label: string; value: string; mono?: boolean }) {
  return (
    <div>
      <dt className="text-xs font-medium text-muted-foreground">{label}</dt>
      <dd className={`mt-1 break-words text-sm text-foreground ${mono ? "font-mono" : ""}`}>{value || "—"}</dd>
    </div>
  );
}

export function CodeAuditDetailsDrawer({
  open,
  run,
  accessToken,
  startDate,
  endDate,
  onClose,
  onOpenOriginalLog,
}: CodeAuditDetailsDrawerProps) {
  const { t } = useTranslation();
  const [originalLogState, setOriginalLogState] = useState<{
    runKey: string;
    status: "loading" | "missing";
  } | null>(null);
  const runKey = `${run?.request_id ?? ""}:${run?.guardrail_name ?? ""}`;
  const originalLogStatus = originalLogState?.runKey === runKey ? originalLogState.status : "idle";
  const hasRunIdentity = Boolean(run?.request_id && run?.guardrail_name);
  const detailQueryEnabled = open && Boolean(accessToken) && hasRunIdentity;

  const detailQuery = useQuery({
    queryKey: ["codeAuditRunDetail", accessToken, run?.request_id, run?.guardrail_name],
    queryFn: () => getCodeAuditRunDetail(accessToken, run?.request_id as string, run?.guardrail_name as string),
    enabled: detailQueryEnabled,
  });

  const detailRun: CodeAuditRunDetail | undefined = detailQuery.data?.run;
  const displayRun = detailRun ?? run;
  const findings = detailQuery.data?.findings ?? [];
  const style = displayRun ? statusStyle[displayRun.audit_status] : statusStyle.not_run;
  const StatusIcon = style.icon;

  const actorLabel = displayRun?.user_email || displayRun?.user_id || t("codeAudit.details.unknownUser");

  const loadOriginalLog = async () => {
    if (!displayRun || !accessToken) return;
    setOriginalLogState({ runKey, status: "loading" });
    try {
      const spendLogQuery = {
        accessToken,
        start_date: `${startDate} 00:00:00`,
        end_date: `${endDate} 23:59:59`,
        page: 1,
        page_size: 10,
        params: { request_id: displayRun.request_id },
      };
      const response = await uiSpendLogsCall(spendLogQuery);
      const original = (response.data as LogEntry[]).find((entry) => entry.request_id === displayRun.request_id);
      if (!original) {
        setOriginalLogState({ runKey, status: "missing" });
        return;
      }
      onOpenOriginalLog(original);
      setOriginalLogState(null);
    } catch {
      setOriginalLogState({ runKey, status: "missing" });
    }
  };

  return (
    <Sheet
      open={open}
      onOpenChange={(nextOpen) => {
        if (!nextOpen) {
          setOriginalLogState(null);
          onClose();
        }
      }}
    >
      <SheetContent
        side="right"
        className="overflow-y-auto p-0 data-[side=right]:w-full data-[side=right]:sm:max-w-[680px]"
      >
        <SheetHeader className="border-b border-border px-6 py-5 pr-12">
          <SheetTitle className="flex items-center gap-2 text-lg">
            <FileSearch className="size-5" />
            {t("codeAudit.details.title")}
          </SheetTitle>
          <SheetDescription>{t("codeAudit.details.description")}</SheetDescription>
        </SheetHeader>

        {!displayRun ? null : (
          <div className="space-y-6 p-6">
            <section className="rounded-lg border border-border bg-card p-4">
              <div className="flex flex-wrap items-start justify-between gap-3">
                <div>
                  <div className="flex flex-wrap items-center gap-2">
                    <span
                      className={`inline-flex items-center gap-1 rounded-sm border px-2 py-0.5 text-xs font-medium ${style.className}`}
                    >
                      <StatusIcon className="size-3.5" />
                      {t(`codeAudit.actions.${displayRun.audit_status}`, {
                        defaultValue: displayRun.audit_status.replace("_", " "),
                      })}
                    </span>
                    <span className="text-sm font-medium text-foreground">{displayRun.model ?? "—"}</span>
                  </div>
                  <p className="mt-2 font-mono text-xs text-muted-foreground">{displayRun.request_id}</p>
                </div>
                <div className="flex items-center gap-1.5 text-xs text-muted-foreground">
                  <Clock3 className="size-3.5" />
                  {new Date(displayRun.timestamp).toLocaleString()}
                </div>
              </div>
            </section>

            <section className="rounded-lg border border-border bg-card p-4">
              <div className="mb-4 flex items-center gap-2">
                <UserRound className="size-4 text-muted-foreground" />
                <h3 className="text-sm font-semibold text-foreground">{t("codeAudit.details.identity")}</h3>
              </div>
              <dl className="grid gap-4 sm:grid-cols-2">
                <DetailItem label={t("codeAudit.details.user")} value={actorLabel} />
                <DetailItem label={t("codeAudit.details.userId")} value={displayRun.user_id ?? ""} mono />
                <DetailItem
                  label={t("codeAudit.details.team")}
                  value={displayRun.team_alias || displayRun.team_id || ""}
                />
                <DetailItem label={t("codeAudit.details.key")} value={displayRun.key_alias ?? ""} />
                <DetailItem label={t("codeAudit.details.guardrail")} value={displayRun.guardrail_name} mono />
                <DetailItem
                  label={t("codeAudit.details.startedAt")}
                  value={new Date(displayRun.timestamp).toLocaleString()}
                />
                {detailRun?.finished_at && (
                  <DetailItem
                    label={t("codeAudit.details.finishedAt")}
                    value={new Date(detailRun.finished_at).toLocaleString()}
                  />
                )}
                {detailRun && <DetailItem label={t("codeAudit.details.inputType")} value={detailRun.input_type} />}
                {displayRun.latency_ms != null && (
                  <DetailItem label={t("codeAudit.details.latency")} value={`${displayRun.latency_ms.toFixed(2)} ms`} />
                )}
              </dl>
            </section>

            <section>
              <div className="mb-3 flex items-center justify-between gap-3">
                <h3 className="text-sm font-semibold text-foreground">{t("codeAudit.details.findings")}</h3>
                <span className="text-xs text-muted-foreground">
                  {t("codeAudit.findingCount", { count: findings.length })}
                </span>
              </div>
              <FindingsContent isLoading={detailQuery.isLoading} isError={detailQuery.isError} findings={findings} />
            </section>

            <section className="rounded-lg border border-border bg-muted/40 p-4">
              <h3 className="text-sm font-semibold text-foreground">{t("codeAudit.details.originalTitle")}</h3>
              <p className="mt-1 text-xs leading-5 text-muted-foreground">
                {t("codeAudit.details.originalDescription")}
              </p>
              <Button
                className="mt-3"
                variant="outline"
                size="sm"
                onClick={loadOriginalLog}
                disabled={originalLogStatus === "loading"}
              >
                {originalLogStatus === "loading" ? (
                  <Loader2 className="size-4 animate-spin" />
                ) : (
                  <ExternalLink className="size-4" />
                )}
                {t("codeAudit.details.openOriginal")}
              </Button>
              {originalLogStatus === "missing" && (
                <p
                  role="status"
                  className="mt-3 rounded-md border border-warning/20 bg-warning/10 p-3 text-xs text-warning"
                >
                  {t("codeAudit.details.originalUnavailable")}
                </p>
              )}
            </section>
          </div>
        )}
      </SheetContent>
    </Sheet>
  );
}
