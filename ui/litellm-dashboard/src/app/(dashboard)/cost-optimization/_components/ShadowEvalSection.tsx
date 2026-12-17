"use client";

import React, { useMemo, useState } from "react";
import type { TFunction } from "i18next";
import { Trans, useTranslation } from "react-i18next";

import useAuthorized from "@/app/(dashboard)/hooks/useAuthorized";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { CircleHelp } from "lucide-react";

import { Card } from "@/components/ui/card";
import { Tooltip, TooltipContent, TooltipProvider, TooltipTrigger } from "@/components/ui/tooltip";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { ApiError } from "@/lib/http/client";

import { usd } from "./costOptimizationUtils";
import { StartForm } from "./ShadowEvalStartForm";
import {
  useShadowEvalJob,
  useShadowEvalJobs,
  useStopShadowEval,
  type ShadowEvalJob,
  type ShadowEvalJobTarget,
  type ShadowEvalSlice,
} from "./useShadowEval";

const pct = (value: number): string => `${value.toFixed(1)}%`;

const MIN_TURNS_FOR_CONFIDENCE = 30;

type ShadowEvalDirection = ShadowEvalJob["direction"];

const otherArmLabel = (direction: ShadowEvalDirection, t: TFunction): string =>
  direction === "reverse"
    ? t("costOptimization.shadowEval.arm.baseline")
    : t("costOptimization.shadowEval.arm.currentModel");

const routerWinRate = (direction: ShadowEvalDirection, slice: ShadowEvalSlice): number =>
  direction === "reverse" ? slice.real_win_rate_pct : slice.shadow_win_rate_pct;

const otherArmWinRate = (direction: ShadowEvalDirection, slice: ShadowEvalSlice): number =>
  direction === "reverse" ? slice.shadow_win_rate_pct : slice.real_win_rate_pct;

const routerArmSpend = (direction: ShadowEvalDirection, results: NonNullable<ShadowEvalJob["results"]>): number =>
  direction === "reverse" ? results.sampled_real_spend : results.sampled_shadow_spend;

const otherArmSpend = (direction: ShadowEvalDirection, results: NonNullable<ShadowEvalJob["results"]>): number =>
  direction === "reverse" ? results.sampled_shadow_spend : results.sampled_real_spend;

const routerSliceSpend = (direction: ShadowEvalDirection, slice: ShadowEvalSlice): number =>
  direction === "reverse" ? slice.real_spend : slice.shadow_spend;

const otherSliceSpend = (direction: ShadowEvalDirection, slice: ShadowEvalSlice): number =>
  direction === "reverse" ? slice.shadow_spend : slice.real_spend;

const routerMatchedOrBeatPct = (
  direction: ShadowEvalDirection,
  results: NonNullable<ShadowEvalJob["results"]>,
): number =>
  direction === "reverse"
    ? 100 - results.overall_shadow_win_rate_pct
    : results.overall_shadow_win_rate_pct + results.overall_tie_rate_pct;

export const shadowedTargetLabel = (target: ShadowEvalJobTarget): string =>
  target.target_alias ||
  target.key_name ||
  (target.target_type === "key" ? `${target.target_id.slice(0, 10)}…` : target.target_id);

const shadowedTargetsLabel = (job: ShadowEvalJob, t: TFunction): string =>
  job.targets.length === 1
    ? shadowedTargetLabel(job.targets[0])
    : t("costOptimization.shadowEval.targetsCount", { count: job.targets.length });

const totalBudget = (job: ShadowEvalJob): number | null =>
  job.targets.reduce<number | null>(
    (sum, target) => (sum === null || target.max_budget == null ? null : sum + target.max_budget),
    0,
  );

const totalSpend = (job: ShadowEvalJob): number => job.targets.reduce((sum, target) => sum + (target.spend ?? 0), 0);

const targetSpent = (target: ShadowEvalJobTarget): boolean => {
  const spendBudgetReached = target.max_budget != null && target.spend != null && target.spend >= target.max_budget;
  const turnValveReached = target.attempt_count != null && target.attempt_count >= target.max_turns;
  return spendBudgetReached || turnValveReached;
};

const targetStatus = (job: ShadowEvalJob, target: ShadowEvalJobTarget): string => {
  if (job.status === "completed" || (target.stopped_at == null && targetSpent(target))) return "completed";
  return target.stopped_at != null ? "stopped" : "running";
};

const jobRouters = (job: ShadowEvalJob): string => (job.router_names ?? [job.router_name]).join(", ");

type JobHeadlineKey =
  | "costOptimization.shadowEval.job.reverseHeadlineWithModels"
  | "costOptimization.shadowEval.job.reverseHeadline"
  | "costOptimization.shadowEval.job.forwardHeadlineWithModels"
  | "costOptimization.shadowEval.job.forwardHeadline";

const jobHeadlineKey = (direction: ShadowEvalDirection, hasModels: boolean): JobHeadlineKey => {
  if (direction === "reverse" && hasModels) return "costOptimization.shadowEval.job.reverseHeadlineWithModels";
  if (direction === "reverse") return "costOptimization.shadowEval.job.reverseHeadline";
  if (hasModels) return "costOptimization.shadowEval.job.forwardHeadlineWithModels";
  return "costOptimization.shadowEval.job.forwardHeadline";
};

const JobHeadline: React.FC<{ job: ShadowEvalJob }> = ({ job }) => {
  const { t } = useTranslation();
  const models = job.models ?? [];
  const hasModels = models.length > 0;
  return (
    <Trans
      i18nKey={jobHeadlineKey(job.direction, hasModels)}
      values={{
        percentage: job.shadow_percentage,
        targets: shadowedTargetsLabel(job, t),
        routers: jobRouters(job),
        baseline: job.baseline_model,
        models: models.join(", "),
      }}
      components={{
        targets: <span className="font-mono text-xs" />,
        routers: <span className="font-mono text-xs" />,
        baseline: <span className="font-mono text-xs" />,
        models: <span className="font-mono text-xs" />,
      }}
    />
  );
};

const isActive = (job: ShadowEvalJob): boolean => job.status === "running";

const endsIn = (endsAt: string | null | undefined, t: TFunction): string | null => {
  if (!endsAt) return null;
  const remainingMs = new Date(endsAt).getTime() - Date.now();
  if (!Number.isFinite(remainingMs)) return null;
  if (remainingMs <= 0) return t("costOptimization.shadowEval.job.endingNow");
  const days = Math.round(remainingMs / 86_400_000);
  return days >= 2
    ? t("costOptimization.shadowEval.job.endsInDays", { days })
    : t("costOptimization.shadowEval.job.endsWithinDay");
};

const STATUS_STYLES: Record<string, string> = {
  running: "bg-info/10 text-info",
  completed: "bg-success/10 text-success",
  stopped: "bg-secondary text-muted-foreground",
};

const statusLabel = (status: string, t: TFunction): string => {
  if (status === "running") return t("costOptimization.shadowEval.status.running");
  if (status === "completed") return t("costOptimization.shadowEval.status.completed");
  return t("costOptimization.shadowEval.status.stopped");
};

const StatusBadge: React.FC<{ status: string }> = ({ status }) => {
  const { t } = useTranslation();
  return (
    <Badge variant="secondary" className={STATUS_STYLES[status] ?? STATUS_STYLES.stopped}>
      {statusLabel(status, t)}
    </Badge>
  );
};

const SliceTable: React.FC<{
  groupHeader: string;
  direction: ShadowEvalDirection;
  slices: readonly ShadowEvalSlice[];
}> = ({ groupHeader, direction, slices }) => {
  const { t, i18n } = useTranslation();
  const otherArm = otherArmLabel(direction, t);
  return (
    <Table>
    <TableHeader>
      <TableRow>
        <TableHead>{groupHeader}</TableHead>
        {[
          t("costOptimization.shadowEval.results.judgedTurns"),
          t("costOptimization.shadowEval.results.routerWins"),
          t("costOptimization.shadowEval.results.winsByArm", { arm: otherArm }),
          t("costOptimization.shadowEval.results.ties"),
          t("costOptimization.shadowEval.results.judgeConfidence"),
          t("costOptimization.shadowEval.results.routerCost"),
          t("costOptimization.shadowEval.results.costByArm", { arm: otherArm }),
        ].map((label) => (
          <TableHead key={label} className="text-right">
            {label}
          </TableHead>
        ))}
      </TableRow>
    </TableHeader>
    <TableBody>
      {slices.map((slice) => (
        <TableRow key={slice.group}>
          <TableCell className="font-medium text-foreground">
            {slice.group}
            {slice.turn_count < MIN_TURNS_FOR_CONFIDENCE && (
              <span className="ml-2 text-xs font-normal text-muted-foreground">
                {t("costOptimization.shadowEval.results.lowSample")}
              </span>
            )}
          </TableCell>
          <TableCell className="text-right tabular-nums">
            {slice.turn_count.toLocaleString(i18n.language)}
          </TableCell>
          <TableCell className="text-right font-medium tabular-nums text-foreground">
            {pct(routerWinRate(direction, slice))}
          </TableCell>
          <TableCell className="text-right tabular-nums">{pct(otherArmWinRate(direction, slice))}</TableCell>
          <TableCell className="text-right tabular-nums">{pct(slice.tie_rate_pct)}</TableCell>
          <TableCell className="text-right tabular-nums">{slice.avg_judge_confidence.toFixed(2)}</TableCell>
          <TableCell className="text-right tabular-nums">
            {routerSliceSpend(direction, slice) > 0 ? usd(routerSliceSpend(direction, slice)) : "-"}
          </TableCell>
          <TableCell className="text-right tabular-nums">
            {otherSliceSpend(direction, slice) > 0 ? usd(otherSliceSpend(direction, slice)) : "-"}
          </TableCell>
        </TableRow>
      ))}
    </TableBody>
  </Table>
  );
};

const CostComparison: React.FC<{
  direction: ShadowEvalDirection;
  results: NonNullable<ShadowEvalJob["results"]>;
}> = ({ direction, results }) => {
  const { t, i18n } = useTranslation();
  const routerSpend = routerArmSpend(direction, results);
  const otherSpend = otherArmSpend(direction, results);
  if (routerSpend <= 0 || otherSpend <= 0) return null;
  const savingsPct = otherSpend > 0 ? ((otherSpend - routerSpend) / otherSpend) * 100 : null;
  const cacheHits = results.by_tier.reduce((sum, slice) => sum + slice.cache_hit_turns, 0);
  const comparisonLabel =
    direction === "reverse"
      ? t("costOptimization.shadowEval.results.costComparison.baseline")
      : t("costOptimization.shadowEval.results.costComparison.currentModel");
  const cacheText =
    cacheHits > 0
      ? t("costOptimization.shadowEval.results.costComparison.cacheExcluded", {
          count: cacheHits.toLocaleString(i18n.language),
        })
      : "";
  return (
    <div className="flex min-w-[240px] flex-1 flex-col gap-1 border-t px-6 py-4 sm:border-l sm:border-t-0">
      <p className="flex items-center gap-1 text-[11px] uppercase tracking-wide text-muted-foreground">
        {comparisonLabel}
        <TooltipProvider>
          <Tooltip>
            <TooltipTrigger render={<CircleHelp className="size-3.5 shrink-0 cursor-help" />} />
            <TooltipContent>
              {t("costOptimization.shadowEval.results.costComparison.tooltip")}
            </TooltipContent>
          </Tooltip>
        </TooltipProvider>
      </p>
      <p
        className={`text-3xl font-semibold ${savingsPct != null && savingsPct > 0 ? "text-success" : "text-foreground"}`}
      >
        {savingsPct != null
          ? `${savingsPct > 0 ? "-" : "+"}${Math.abs(savingsPct).toFixed(1)}%`
          : t("costOptimization.shadowEval.results.costComparison.notAvailable")}
      </p>
      <p className="text-xs text-muted-foreground">
        {t("costOptimization.shadowEval.results.costComparison.summary", {
          router: usd(routerSpend),
          other: usd(otherSpend),
        })}
        {cacheText}
      </p>
    </div>
  );
};

const VerdictBar: React.FC<{ direction: ShadowEvalDirection; results: NonNullable<ShadowEvalJob["results"]> }> = ({
  direction,
  results,
}) => {
  const { t } = useTranslation();
  const ties = results.overall_tie_rate_pct;
  const routerWins =
    direction === "reverse"
      ? Math.max(0, 100 - results.overall_shadow_win_rate_pct - ties)
      : results.overall_shadow_win_rate_pct;
  const segments = [
    { label: t("costOptimization.shadowEval.results.verdict.routerWon"), value: routerWins, fill: "bg-success" },
    { label: t("costOptimization.shadowEval.results.verdict.tie"), value: ties, fill: "bg-success/20" },
    {
      label: t("costOptimization.shadowEval.results.verdict.wonByArm", { arm: otherArmLabel(direction, t) }),
      value: Math.max(0, 100 - routerWins - ties),
      fill: "bg-muted-foreground/30",
    },
  ];
  return (
    <div className="space-y-2 border-b px-6 py-4">
      <div
        className="flex h-2 w-full overflow-hidden rounded-full"
        role="img"
        aria-label={t("costOptimization.shadowEval.results.verdict.aria")}
      >
        {segments
          .filter((segment) => segment.value > 0)
          .map((segment) => (
            <div key={segment.label} className={segment.fill} style={{ width: `${segment.value}%` }} />
          ))}
      </div>
      <div className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-muted-foreground">
        {segments.map((segment) => (
          <span key={segment.label} className="flex items-center gap-1.5">
            <span className={`size-2 rounded-full ${segment.fill}`} />
            {segment.label} {pct(segment.value)}
          </span>
        ))}
      </div>
    </div>
  );
};

const TargetTable: React.FC<{ job: ShadowEvalJob }> = ({ job }) => {
  const { t, i18n } = useTranslation();
  const otherArm = otherArmLabel(job.direction, t);
  return (
    <Table>
      <TableHeader>
        <TableRow>
          <TableHead>{t("costOptimization.shadowEval.results.target")}</TableHead>
          <TableHead>{t("costOptimization.shadowEval.results.status")}</TableHead>
          {[
            t("costOptimization.shadowEval.results.budgetUsed"),
            t("costOptimization.shadowEval.results.routerWins"),
            t("costOptimization.shadowEval.results.winsByArm", { arm: otherArm }),
          ].map((label) => (
            <TableHead key={label} className="text-right">
              {label}
            </TableHead>
          ))}
        </TableRow>
      </TableHeader>
      <TableBody>
        {job.targets.map((target) => {
          const slice = target.verdicts;
          return (
            <TableRow key={`${target.target_type}:${target.target_id}`}>
              <TableCell className="font-medium text-foreground">
                {shadowedTargetLabel(target)}
                {target.target_type !== "key" && (
                  <span className="ml-2 text-xs font-normal text-muted-foreground">{target.target_type}</span>
                )}
              </TableCell>
              <TableCell>
                <StatusBadge status={targetStatus(job, target)} />
              </TableCell>
              <TableCell className="text-right tabular-nums">
                {target.max_budget != null
                  ? `${usd(target.spend ?? 0)} / ${usd(target.max_budget)}`
                  : t("costOptimization.shadowEval.results.turnsBudget", {
                      used: (target.attempt_count ?? slice?.turn_count ?? 0).toLocaleString(i18n.language),
                      max: target.max_turns.toLocaleString(i18n.language),
                    })}
              </TableCell>
              {slice ? (
                <>
                  <TableCell className="text-right font-medium tabular-nums text-foreground">
                    {pct(routerWinRate(job.direction, slice))}
                  </TableCell>
                  <TableCell className="text-right tabular-nums">
                    {pct(otherArmWinRate(job.direction, slice))}
                  </TableCell>
                </>
              ) : (
                <TableCell colSpan={2} className="text-right text-muted-foreground">
                  {t("costOptimization.shadowEval.results.noVerdictsYet")}
                </TableCell>
              )}
            </TableRow>
          );
        })}
      </TableBody>
    </Table>
  );
};

const emptyResultsText = (job: ShadowEvalJob, resultsError: boolean, t: TFunction): string => {
  if (resultsError) return t("costOptimization.shadowEval.results.loadFailedRetrying");
  if (isActive(job)) return t("costOptimization.shadowEval.results.collecting");
  if (job.judged_count === 0) return t("costOptimization.shadowEval.results.noneRecorded");
  return t("costOptimization.shadowEval.results.loading");
};

const ResultsBody: React.FC<{ job: ShadowEvalJob; resultsError?: boolean }> = ({ job, resultsError = false }) => {
  const { t, i18n } = useTranslation();
  const results = job.results;
  const hasVerdicts = results != null && (results.by_tier.length > 0 || results.by_current_model.length > 0);
  return (
    <>
      {job.targets.length > 1 && (
        <div className="border-b">
          <TargetTable job={job} />
        </div>
      )}
      {/* results == null re-stated for TS narrowing; hasVerdicts alone cannot narrow it */}
      {!hasVerdicts || results == null ? (
        <p className="px-6 py-8 text-center text-sm text-muted-foreground">{emptyResultsText(job, resultsError, t)}</p>
      ) : (
        <>
          <div className="flex flex-wrap border-b">
            <div className="flex min-w-[240px] flex-1 flex-col gap-1 px-6 py-4">
              <p className="text-[11px] uppercase tracking-wide text-muted-foreground">
                {t("costOptimization.shadowEval.results.routerMatchedOrBeat", {
                  comparison:
                    job.direction === "reverse"
                      ? t("costOptimization.shadowEval.arm.theBaseline")
                      : t("costOptimization.shadowEval.arm.yourCurrentModel"),
                })}
              </p>
              <p className="text-3xl font-semibold text-foreground">
                {pct(routerMatchedOrBeatPct(job.direction, results))}
              </p>
              <p className="text-xs text-muted-foreground">
                {t("costOptimization.shadowEval.results.ofJudgedResponses", {
                  count: (job.judged_count ?? 0).toLocaleString(i18n.language),
                })}
              </p>
            </div>
            <CostComparison direction={job.direction} results={results} />
          </div>
          <VerdictBar direction={job.direction} results={results} />
          {(results.by_router ?? []).length > 1 && (
            <div className="border-b">
              <SliceTable
                groupHeader={t("costOptimization.shadowEval.results.groupHeaders.router")}
                direction={job.direction}
                slices={results.by_router ?? []}
              />
            </div>
          )}
          {results.by_current_model.length > 0 && (
            <SliceTable
              groupHeader={
                job.direction === "reverse"
                  ? t("costOptimization.shadowEval.results.groupHeaders.routerPick")
                  : t("costOptimization.shadowEval.results.groupHeaders.comparedAgainst")
              }
              direction={job.direction}
              slices={results.by_current_model}
            />
          )}
          {results.by_tier.length > 0 && (
            <div className={results.by_current_model.length > 0 ? "border-t" : ""}>
              <SliceTable
                groupHeader={t("costOptimization.shadowEval.results.groupHeaders.promptDifficulty")}
                direction={job.direction}
                slices={results.by_tier}
              />
            </div>
          )}
        </>
      )}
    </>
  );
};

const JobResults: React.FC<{
  job: ShadowEvalJob;
  onStop: () => void;
  stopPending: boolean;
  resultsError?: boolean;
  readOnly?: boolean;
}> = ({ job, onStop, stopPending, resultsError = false, readOnly = false }) => {
  const { t, i18n } = useTranslation();
  const active = isActive(job);
  const remaining = endsIn(job.ends_at, t);
  const budget = totalBudget(job);
  const spendText =
    budget === null
      ? t("costOptimization.shadowEval.job.evalSpend", { spend: usd(totalSpend(job)) })
      : t("costOptimization.shadowEval.job.evaluationOfBudget", {
          spend: usd(totalSpend(job)),
          budget: usd(budget),
        });
  const summary = [
    t("costOptimization.shadowEval.job.turnsJudged", {
      count: (job.judged_count ?? 0).toLocaleString(i18n.language),
    }),
    t("costOptimization.shadowEval.job.errored", {
      count: (job.error_count ?? 0).toLocaleString(i18n.language),
    }),
    spendText,
    ...(active && remaining ? [remaining] : []),
  ].join(" · ");
  return (
    <Card className="overflow-hidden py-0">
      <div className="flex flex-wrap items-center justify-between gap-3 border-b px-6 py-4">
        <div className="flex items-center gap-3">
          <StatusBadge status={job.status} />
          <div>
            <p className="text-sm font-medium text-foreground">
              <JobHeadline job={job} />
            </p>
            <p className="text-xs text-muted-foreground">{summary}</p>
          </div>
        </div>
        {active && !readOnly && (
          <Button variant="outline" size="sm" onClick={onStop} disabled={stopPending}>
            {stopPending
              ? t("costOptimization.shadowEval.job.stopping")
              : t("costOptimization.shadowEval.job.stop")}
          </Button>
        )}
      </div>
      {(job.error_count ?? 0) > 0 && job.last_error != null && (
        <p className="border-b bg-destructive/10 px-6 py-2 text-xs text-destructive">
          {t("costOptimization.shadowEval.job.lastFailure", { error: job.last_error })}
        </p>
      )}
      <ResultsBody job={job} resultsError={resultsError} />
    </Card>
  );
};

const previousSummary = (job: ShadowEvalJob, t: TFunction): string => {
  const results = job.results;
  if (results) return pct(routerMatchedOrBeatPct(job.direction, results));
  return job.judged_count === 0
    ? t("costOptimization.shadowEval.job.noVerdicts")
    : t("costOptimization.shadowEval.job.viewResults");
};

const PreviousJob: React.FC<{ job: ShadowEvalJob }> = ({ job }) => {
  const { t, i18n } = useTranslation();
  const [expanded, setExpanded] = useState(false);
  const { data: detail, isError } = useShadowEvalJob(expanded ? job.job_id : null);
  const shown = detail ?? job;
  const budget = totalBudget(shown);
  const meta =
    shown.judged_count == null
      ? null
      : [
          t("costOptimization.shadowEval.job.judgedShort", {
            count: shown.judged_count.toLocaleString(i18n.language),
          }),
          t("costOptimization.shadowEval.job.erroredShort", {
            count: (shown.error_count ?? 0).toLocaleString(i18n.language),
          }),
          budget === null
            ? t("costOptimization.shadowEval.job.evalSpend", { spend: usd(totalSpend(shown)) })
            : t("costOptimization.shadowEval.job.evalSpendWithBudget", {
                spend: usd(totalSpend(shown)),
                budget: usd(budget),
              }),
          new Date(shown.created_at).toLocaleDateString(i18n.language),
        ].join(" · ");
  return (
    <div className="border-b last:border-b-0">
      <button
        type="button"
        aria-expanded={expanded}
        onClick={() => setExpanded((open) => !open)}
        className="flex w-full flex-wrap items-center justify-between gap-3 px-6 py-3 text-left hover:bg-muted/50"
      >
        <div className="flex items-center gap-3">
          <StatusBadge status={shown.status} />
          <div>
            <p className="text-sm font-medium text-foreground">
              <JobHeadline job={shown} />
            </p>
            <p className="text-xs text-muted-foreground">
              {meta ?? new Date(shown.created_at).toLocaleDateString(i18n.language)}
            </p>
          </div>
        </div>
        <span className="text-sm font-medium text-foreground">{previousSummary(shown, t)}</span>
      </button>
      {expanded && (
        <div className="border-t">
          <ResultsBody job={shown} resultsError={isError} />
        </div>
      )}
    </div>
  );
};

const PreviousJobs: React.FC<{ jobs: readonly ShadowEvalJob[] }> = ({ jobs }) => {
  const { t } = useTranslation();
  const [open, setOpen] = useState(false);
  if (jobs.length === 0) return null;
  return (
    <Card className="overflow-hidden py-0">
      <button
        type="button"
        aria-expanded={open}
        onClick={() => setOpen((prev) => !prev)}
        className="flex w-full items-center justify-between gap-3 px-6 py-3 text-left hover:bg-muted/50"
      >
        <span className="text-sm font-medium text-foreground">
          {t("costOptimization.shadowEval.previous.title", { count: jobs.length })}
        </span>
        <span className="text-xs text-muted-foreground">
          {open ? t("costOptimization.shadowEval.previous.hide") : t("costOptimization.shadowEval.previous.show")}
        </span>
      </button>
      {open && (
        <div className="border-t">
          {jobs.map((job) => (
            <PreviousJob key={job.job_id} job={job} />
          ))}
        </div>
      )}
    </Card>
  );
};

const JobCard: React.FC<{ job: ShadowEvalJob; readOnly: boolean }> = ({ job, readOnly }) => {
  const { data: detail, isError } = useShadowEvalJob(job.job_id);
  const stop = useStopShadowEval();
  const shown = detail ?? job;
  return (
    <JobResults
      job={shown}
      onStop={() => stop.mutate(shown.job_id)}
      stopPending={stop.isPending}
      resultsError={isError}
      readOnly={readOnly}
    />
  );
};

const ShadowEvalSection: React.FC = () => {
  const { t } = useTranslation();
  const { data: jobs, error, isPending } = useShadowEvalJobs();
  const { isViewOnly } = useAuthorized();
  const { showcased, listed } = useMemo(() => {
    const active = (jobs ?? []).filter(isActive);
    const finished = (jobs ?? []).filter((job) => !isActive(job));
    const shown = active.length > 0 ? active : finished.slice(0, 1);
    return { showcased: shown, listed: finished.filter((job) => !shown.includes(job)) };
  }, [jobs]);

  if (error instanceof ApiError && error.status === 403) return null;

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-baseline gap-2">
        <h2 className="text-xl font-semibold text-foreground">{t("costOptimization.shadowEval.title")}</h2>
        <p className="text-sm text-muted-foreground">{t("costOptimization.shadowEval.description")}</p>
      </div>

      {error != null && (
        <p className="text-sm text-destructive">{t("costOptimization.shadowEval.loadFailed")}</p>
      )}

      {isPending && error == null && (
        <p className="text-sm text-muted-foreground">{t("costOptimization.shadowEval.loading")}</p>
      )}

      {showcased.map((job) => (
        <JobCard key={job.job_id} job={job} readOnly={isViewOnly} />
      ))}

      {!isViewOnly && <StartForm />}

      <PreviousJobs jobs={listed} />
    </div>
  );
};

export default ShadowEvalSection;
