"use client";

import {
  ConfigType,
  GeneralSettingsFieldName,
  useDeleteProxyConfigField,
  useProxyConfig,
} from "@/app/(dashboard)/hooks/proxyConfig/useProxyConfig";
import {
  StoreRequestInSpendLogsParams,
  useRunLogCleanupNow,
  useStoreRequestInSpendLogs,
} from "@/app/(dashboard)/hooks/storeRequestInSpendLogs/useStoreRequestInSpendLogs";
import { toast } from "@/lib/toast";
import { parseErrorMessage } from "@/components/shared/errorUtils";
import { FieldGroup } from "@/components/ui/field";
import { FormField } from "@/components/shared/form/FormField";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { InputGroup, InputGroupAddon, InputGroupInput } from "@/components/ui/input-group";
import { Switch } from "@/components/ui/switch";
import { Tooltip, TooltipContent, TooltipProvider, TooltipTrigger } from "@/components/ui/tooltip";
import { UiLoadingSpinner } from "@/components/ui/ui-loading-spinner";
import { Skeleton } from "@/components/ui/skeleton";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Archive, CalendarClock, CircleHelp, Clock, Play } from "lucide-react";
import type { ParseKeys } from "i18next";
import React, { useCallback, useMemo } from "react";
import { useForm, useWatch } from "react-hook-form";
import { useTranslation } from "react-i18next";
import { buildCleanupCron, parseCleanupCron, type CleanupFrequency, type CleanupSchedule } from "./cleanupSchedule";

const STORE_PROMPTS_FIELD_NAME = "store_prompts_in_spend_logs";

interface OptionalField {
  readonly name: GeneralSettingsFieldName;
  readonly kind: "duration" | "count";
  readonly label: ParseKeys;
  readonly placeholder: ParseKeys;
  readonly fallbackTooltip: ParseKeys;
}

const RETENTION_FIELDS: readonly OptionalField[] = [
  {
    name: GeneralSettingsFieldName.MAXIMUM_SPEND_LOGS_RETENTION_PERIOD,
    kind: "duration",
    label: "adminPanel.loggingSettings.fields.retentionPeriod.label",
    placeholder: "adminPanel.loggingSettings.fields.retentionPeriod.placeholder",
    fallbackTooltip: "adminPanel.loggingSettings.fields.retentionPeriod.hint",
  },
  {
    name: GeneralSettingsFieldName.MAXIMUM_CODE_AUDIT_RETENTION_PERIOD,
    kind: "duration",
    label: "adminPanel.loggingSettings.fields.codeAuditRetentionPeriod.label",
    placeholder: "adminPanel.loggingSettings.fields.codeAuditRetentionPeriod.placeholder",
    fallbackTooltip: "adminPanel.loggingSettings.fields.codeAuditRetentionPeriod.hint",
  },
];

const CLEANUP_BOUND_FIELDS: readonly OptionalField[] = [
  {
    name: GeneralSettingsFieldName.MAXIMUM_SPEND_LOGS_CLEANUP_BATCH_SIZE,
    kind: "count",
    label: "adminPanel.loggingSettings.fields.cleanupBatchSize.label",
    placeholder: "adminPanel.loggingSettings.fields.cleanupBatchSize.placeholder",
    fallbackTooltip: "adminPanel.loggingSettings.fields.cleanupBatchSize.hint",
  },
  {
    name: GeneralSettingsFieldName.MAXIMUM_SPEND_LOGS_CLEANUP_MAX_BATCHES,
    kind: "count",
    label: "adminPanel.loggingSettings.fields.cleanupMaxBatches.label",
    placeholder: "adminPanel.loggingSettings.fields.cleanupMaxBatches.placeholder",
    fallbackTooltip: "adminPanel.loggingSettings.fields.cleanupMaxBatches.hint",
  },
  {
    name: GeneralSettingsFieldName.MAXIMUM_SPEND_LOGS_CLEANUP_RUN_BUDGET,
    kind: "duration",
    label: "adminPanel.loggingSettings.fields.cleanupRunBudget.label",
    placeholder: "adminPanel.loggingSettings.fields.cleanupRunBudget.placeholder",
    fallbackTooltip: "adminPanel.loggingSettings.fields.cleanupRunBudget.hint",
  },
  {
    name: GeneralSettingsFieldName.MAXIMUM_SPEND_LOGS_CLEANUP_BATCH_TIMEOUT,
    kind: "duration",
    label: "adminPanel.loggingSettings.fields.cleanupBatchTimeout.label",
    placeholder: "adminPanel.loggingSettings.fields.cleanupBatchTimeout.placeholder",
    fallbackTooltip: "adminPanel.loggingSettings.fields.cleanupBatchTimeout.hint",
  },
];

const OPTIONAL_FIELDS: readonly OptionalField[] = [...RETENTION_FIELDS, ...CLEANUP_BOUND_FIELDS];

const MINIMUM_COUNT = 1;
const WEEKDAY_OPTIONS = [
  { value: "1", label: "adminPanel.loggingSettings.schedule.weekday.values.1" },
  { value: "2", label: "adminPanel.loggingSettings.schedule.weekday.values.2" },
  { value: "3", label: "adminPanel.loggingSettings.schedule.weekday.values.3" },
  { value: "4", label: "adminPanel.loggingSettings.schedule.weekday.values.4" },
  { value: "5", label: "adminPanel.loggingSettings.schedule.weekday.values.5" },
  { value: "6", label: "adminPanel.loggingSettings.schedule.weekday.values.6" },
  { value: "0", label: "adminPanel.loggingSettings.schedule.weekday.values.0" },
] as const satisfies readonly { value: string; label: ParseKeys }[];

interface LoggingSettingsFormValues {
  store_prompts_in_spend_logs: boolean;
  maximum_spend_logs_retention_period: string;
  maximum_code_audit_retention_period: string;
  maximum_spend_logs_cleanup_cron: string;
  maximum_spend_logs_cleanup_timezone: string;
  maximum_spend_logs_cleanup_archive_enabled: boolean;
  maximum_spend_logs_cleanup_archive_directory: string;
  maximum_spend_logs_cleanup_archive_include_code_audit: boolean;
  cleanup_frequency: CleanupFrequency;
  cleanup_time: string;
  cleanup_weekday: string;
  cleanup_day_of_month: string;
  cleanup_custom_cron: string;
  maximum_spend_logs_cleanup_batch_size: string;
  maximum_spend_logs_cleanup_max_batches: string;
  maximum_spend_logs_cleanup_run_budget: string;
  maximum_spend_logs_cleanup_batch_timeout: string;
}

const duration = (value: string): string | undefined => (value.trim() === "" ? undefined : value);

// antd InputNumber applied `min` and `precision` to the committed value rather
// than only to the display, and it did so on blur, so the raw keystrokes have
// to survive until then or "12.34" commits as 124 instead of 12.
const count = (raw: string): number | undefined => {
  const parsed = Number(raw);
  if (raw.trim() === "" || !Number.isFinite(parsed)) {
    return undefined;
  }
  return Math.max(MINIMUM_COUNT, Math.round(parsed));
};

const countDisplay = (raw: string): string => {
  const normalized = count(raw);
  return normalized === undefined ? "" : String(normalized);
};

const buildUpdateParams = (formValues: LoggingSettingsFormValues): StoreRequestInSpendLogsParams => {
  const retentionPeriod = duration(formValues.maximum_spend_logs_retention_period);
  const codeAuditRetentionPeriod = duration(formValues.maximum_code_audit_retention_period);
  const archiveDirectory = duration(formValues.maximum_spend_logs_cleanup_archive_directory);
  const batchSize = count(formValues.maximum_spend_logs_cleanup_batch_size);
  const maxBatches = count(formValues.maximum_spend_logs_cleanup_max_batches);
  const runBudget = duration(formValues.maximum_spend_logs_cleanup_run_budget);
  const batchTimeout = duration(formValues.maximum_spend_logs_cleanup_batch_timeout);
  const schedule: CleanupSchedule = {
    frequency: formValues.cleanup_frequency,
    time: formValues.cleanup_time,
    weekday: formValues.cleanup_weekday,
    dayOfMonth: formValues.cleanup_day_of_month,
    customCron: formValues.cleanup_custom_cron,
  };

  return {
    store_prompts_in_spend_logs: formValues.store_prompts_in_spend_logs,
    ...(retentionPeriod !== undefined && { maximum_spend_logs_retention_period: retentionPeriod }),
    ...(codeAuditRetentionPeriod !== undefined && {
      maximum_code_audit_retention_period: codeAuditRetentionPeriod,
    }),
    maximum_spend_logs_cleanup_cron: buildCleanupCron(schedule),
    maximum_spend_logs_cleanup_timezone: formValues.maximum_spend_logs_cleanup_timezone.trim() || "Asia/Shanghai",
    maximum_spend_logs_cleanup_archive_enabled: formValues.maximum_spend_logs_cleanup_archive_enabled,
    ...(archiveDirectory !== undefined && {
      maximum_spend_logs_cleanup_archive_directory: archiveDirectory,
    }),
    maximum_spend_logs_cleanup_archive_include_code_audit:
      formValues.maximum_spend_logs_cleanup_archive_include_code_audit,
    ...(batchSize !== undefined && { maximum_spend_logs_cleanup_batch_size: batchSize }),
    ...(maxBatches !== undefined && { maximum_spend_logs_cleanup_max_batches: maxBatches }),
    ...(runBudget !== undefined && { maximum_spend_logs_cleanup_run_budget: runBudget }),
    ...(batchTimeout !== undefined && { maximum_spend_logs_cleanup_batch_timeout: batchTimeout }),
  };
};

// A blank field only needs clearing when something is actually stored for it.
// Asking the proxy to clear a field it has no value for is a 400 whenever no
// general_settings row exists at all, which is the state of every deployment
// that has never saved one, so clearing unconditionally would fail the first
// save on a new proxy and take the rest of the form down with it.
const omittedFieldNames = (
  updateParams: StoreRequestInSpendLogsParams,
  isStored: (name: GeneralSettingsFieldName) => boolean,
): readonly GeneralSettingsFieldName[] =>
  [
    ...OPTIONAL_FIELDS.map((field) => field.name),
    GeneralSettingsFieldName.MAXIMUM_SPEND_LOGS_CLEANUP_ARCHIVE_DIRECTORY,
  ].filter((name) => !(name in updateParams) && isStored(name));

const labelWithHint = (label: string, hint: string): React.ReactNode => (
  <>
    {label}
    <Tooltip>
      <TooltipTrigger render={<CircleHelp className="size-3.5 shrink-0 cursor-help text-muted-foreground" />} />
      <TooltipContent>{hint}</TooltipContent>
    </Tooltip>
  </>
);

interface LoggingSettingsFormProps {
  initialValues: LoggingSettingsFormValues;
  describeField: (name: string, fallback: string) => string;
  isSaving: boolean;
  isRunningNow: boolean;
  onSubmit: (formValues: LoggingSettingsFormValues) => void;
  onRunNow: () => void;
}

const LoggingSettingsForm: React.FC<LoggingSettingsFormProps> = ({
  initialValues,
  describeField,
  isSaving,
  isRunningNow,
  onSubmit,
  onRunNow,
}) => {
  const { t } = useTranslation();
  const form = useForm<LoggingSettingsFormValues>({ defaultValues: initialValues });
  const archiveEnabled = useWatch({
    control: form.control,
    name: "maximum_spend_logs_cleanup_archive_enabled",
  });
  const cleanupFrequency = useWatch({ control: form.control, name: "cleanup_frequency" });

  const submitForm = (formValues: LoggingSettingsFormValues) => {
    if (formValues.maximum_spend_logs_cleanup_archive_enabled) {
      if (!formValues.maximum_spend_logs_cleanup_archive_directory.trim()) {
        form.setError("maximum_spend_logs_cleanup_archive_directory", {
          message: t("adminPanel.loggingSettings.archive.directoryRequired"),
        });
        return;
      }
    }
    try {
      const schedule: CleanupSchedule = {
        frequency: formValues.cleanup_frequency,
        time: formValues.cleanup_time,
        weekday: formValues.cleanup_weekday,
        dayOfMonth: formValues.cleanup_day_of_month,
        customCron: formValues.cleanup_custom_cron,
      };
      buildCleanupCron(schedule);
    } catch (error) {
      form.setError(formValues.cleanup_frequency === "custom" ? "cleanup_custom_cron" : "cleanup_time", {
        message: error instanceof Error ? error.message : String(error),
      });
      return;
    }
    onSubmit(formValues);
  };

  const renderOptionalField = (field: OptionalField) => (
    <FormField
      key={field.name}
      control={form.control}
      name={field.name}
      label={labelWithHint(t(field.label), describeField(field.name, t(field.fallbackTooltip)))}
    >
      {({ ref, onChange, onBlur, value, ...control }) =>
        field.kind === "duration" ? (
          <InputGroup>
            <InputGroupInput
              {...control}
              ref={ref}
              value={String(value ?? "")}
              onChange={(event) => onChange(event.target.value)}
              onBlur={onBlur}
              placeholder={t(field.placeholder)}
            />
            <InputGroupAddon>
              <Clock />
            </InputGroupAddon>
          </InputGroup>
        ) : (
          <Input
            {...control}
            ref={ref}
            type="number"
            value={String(value ?? "")}
            onChange={(event) => onChange(event.target.value)}
            onBlur={(event) => {
              onChange(countDisplay(event.target.value));
              onBlur();
            }}
            placeholder={t(field.placeholder)}
          />
        )
      }
    </FormField>
  );

  return (
    <TooltipProvider>
      <form onSubmit={form.handleSubmit(submitForm)} noValidate>
        <FieldGroup>
          <FormField
            control={form.control}
            name={STORE_PROMPTS_FIELD_NAME}
            label={labelWithHint(
              t("adminPanel.loggingSettings.fields.storePrompts.label"),
              describeField(STORE_PROMPTS_FIELD_NAME, t("adminPanel.loggingSettings.fields.storePrompts.hint")),
            )}
          >
            {({ id, value, onChange, onBlur }) => (
              <Switch id={id} checked={Boolean(value)} onCheckedChange={onChange} onBlur={onBlur} className="w-fit" />
            )}
          </FormField>

          {RETENTION_FIELDS.map(renderOptionalField)}

          <div className="rounded-lg border border-border bg-muted/30 p-4">
            <div className="mb-4 flex items-center gap-2">
              <CalendarClock className="size-4 text-muted-foreground" />
              <div>
                <h3 className="text-sm font-semibold text-foreground">
                  {t("adminPanel.loggingSettings.schedule.title")}
                </h3>
                <p className="text-xs text-muted-foreground">{t("adminPanel.loggingSettings.schedule.description")}</p>
              </div>
            </div>
            <div className="grid gap-4 sm:grid-cols-2">
              <FormField
                control={form.control}
                name="cleanup_frequency"
                label={t("adminPanel.loggingSettings.schedule.frequency.label")}
              >
                {({ id, value, onChange, onBlur }) => (
                  <select
                    id={id}
                    value={value}
                    onChange={(event) => onChange(event.target.value as CleanupFrequency)}
                    onBlur={onBlur}
                    className="h-9 rounded-md border border-border bg-background px-3 text-sm text-foreground"
                  >
                    <option value="daily">{t("adminPanel.loggingSettings.schedule.frequency.daily")}</option>
                    <option value="weekly">{t("adminPanel.loggingSettings.schedule.frequency.weekly")}</option>
                    <option value="monthly">{t("adminPanel.loggingSettings.schedule.frequency.monthly")}</option>
                    <option value="custom">{t("adminPanel.loggingSettings.schedule.frequency.custom")}</option>
                  </select>
                )}
              </FormField>
              <FormField
                control={form.control}
                name="cleanup_time"
                label={t("adminPanel.loggingSettings.schedule.time.label")}
              >
                {({ id, value, onChange, onBlur }) => (
                  <Input
                    id={id}
                    type="time"
                    value={value}
                    onChange={(event) => onChange(event.target.value)}
                    onBlur={onBlur}
                  />
                )}
              </FormField>
              {cleanupFrequency === "weekly" && (
                <FormField
                  control={form.control}
                  name="cleanup_weekday"
                  label={t("adminPanel.loggingSettings.schedule.weekday.label")}
                >
                  {({ id, value, onChange, onBlur }) => (
                    <select
                      id={id}
                      value={value}
                      onChange={(event) => onChange(event.target.value)}
                      onBlur={onBlur}
                      className="h-9 rounded-md border border-border bg-background px-3 text-sm text-foreground"
                    >
                      {WEEKDAY_OPTIONS.map((weekday) => (
                        <option key={weekday.value} value={weekday.value}>
                          {t(weekday.label)}
                        </option>
                      ))}
                    </select>
                  )}
                </FormField>
              )}
              {cleanupFrequency === "monthly" && (
                <FormField
                  control={form.control}
                  name="cleanup_day_of_month"
                  label={t("adminPanel.loggingSettings.schedule.dayOfMonth.label")}
                  description={t("adminPanel.loggingSettings.schedule.dayOfMonth.hint")}
                >
                  {({ id, value, onChange, onBlur }) => (
                    <Input
                      id={id}
                      type="number"
                      min={1}
                      max={31}
                      value={value}
                      onChange={(event) => onChange(event.target.value)}
                      onBlur={onBlur}
                    />
                  )}
                </FormField>
              )}
              {cleanupFrequency === "custom" && (
                <FormField
                  control={form.control}
                  name="cleanup_custom_cron"
                  label={t("adminPanel.loggingSettings.schedule.customCron.label")}
                >
                  {({ ref, ...control }) => (
                    <Input
                      {...control}
                      ref={ref}
                      placeholder={t("adminPanel.loggingSettings.schedule.customCron.placeholder")}
                    />
                  )}
                </FormField>
              )}
              <FormField
                control={form.control}
                name="maximum_spend_logs_cleanup_timezone"
                label={t("adminPanel.loggingSettings.schedule.timezone.label")}
                description={t("adminPanel.loggingSettings.schedule.timezone.hint")}
              >
                {({ ref, ...control }) => <Input {...control} ref={ref} placeholder="Asia/Shanghai" />}
              </FormField>
            </div>
          </div>

          <div className="rounded-lg border border-border bg-muted/30 p-4">
            <div className="mb-4 flex items-center gap-2">
              <Archive className="size-4 text-muted-foreground" />
              <div>
                <h3 className="text-sm font-semibold text-foreground">
                  {t("adminPanel.loggingSettings.archive.title")}
                </h3>
                <p className="text-xs text-muted-foreground">{t("adminPanel.loggingSettings.archive.description")}</p>
              </div>
            </div>
            <FormField
              control={form.control}
              name="maximum_spend_logs_cleanup_archive_enabled"
              label={t("adminPanel.loggingSettings.archive.enabled")}
            >
              {({ id, value, onChange, onBlur }) => (
                <Switch id={id} checked={Boolean(value)} onCheckedChange={onChange} onBlur={onBlur} className="w-fit" />
              )}
            </FormField>
            {archiveEnabled && (
              <div className="mt-4 space-y-4">
                <FormField
                  control={form.control}
                  name="maximum_spend_logs_cleanup_archive_directory"
                  label={t("adminPanel.loggingSettings.archive.directory")}
                  description={t("adminPanel.loggingSettings.archive.directoryHint")}
                >
                  {({ ref, ...control }) => <Input {...control} ref={ref} placeholder="/opt/litellm/backups/cleanup" />}
                </FormField>
                <FormField
                  control={form.control}
                  name="maximum_spend_logs_cleanup_archive_include_code_audit"
                  label={t("adminPanel.loggingSettings.archive.includeCodeAudit")}
                >
                  {({ id, value, onChange, onBlur }) => (
                    <Switch
                      id={id}
                      checked={Boolean(value)}
                      onCheckedChange={onChange}
                      onBlur={onBlur}
                      className="w-fit"
                    />
                  )}
                </FormField>
                <p className="rounded-md border border-border bg-background p-3 text-xs text-muted-foreground">
                  {t("adminPanel.loggingSettings.archive.failClosed")}
                </p>
              </div>
            )}
          </div>

          {CLEANUP_BOUND_FIELDS.map(renderOptionalField)}
        </FieldGroup>

        <div className="mt-6 flex flex-wrap gap-2">
          <Button type="submit" disabled={isSaving || isRunningNow}>
            {isSaving && (
              <UiLoadingSpinner
                role="img"
                aria-label={t("adminPanel.loggingSettings.savingAriaLabel")}
                className="size-4"
              />
            )}
            {isSaving ? t("adminPanel.loggingSettings.saving") : t("adminPanel.loggingSettings.save")}
          </Button>
          <Button type="button" variant="outline" onClick={onRunNow} disabled={isSaving || isRunningNow}>
            {isRunningNow ? <UiLoadingSpinner className="size-4" /> : <Play className="size-4" />}
            {t("adminPanel.loggingSettings.archive.runNow")}
          </Button>
        </div>
      </form>
    </TooltipProvider>
  );
};

const LoggingSettings: React.FC = () => {
  const { t } = useTranslation();
  const { mutate, isPending } = useStoreRequestInSpendLogs();
  const { mutate: runCleanupNow, isPending: isRunningNow } = useRunLogCleanupNow();
  const { mutate: deleteField, isPending: isDeletingField } = useDeleteProxyConfigField();
  const { data: proxyConfigData, isLoading: isLoadingConfig } = useProxyConfig(ConfigType.GENERAL_SETTINGS);

  const describeField = (name: string, fallback: string) =>
    proxyConfigData?.find((field) => field.field_name === name)?.field_description || fallback;

  const storedValue = useCallback(
    (name: string) => proxyConfigData?.find((field) => field.field_name === name)?.field_value,
    [proxyConfigData],
  );

  const isStored = (name: GeneralSettingsFieldName) => {
    const value = storedValue(name);
    return value !== null && value !== undefined;
  };

  const initialValues = useMemo(() => {
    const storedCron = storedValue(GeneralSettingsFieldName.MAXIMUM_SPEND_LOGS_CLEANUP_CRON);
    const schedule = parseCleanupCron(typeof storedCron === "string" ? storedCron : "");
    return {
      store_prompts_in_spend_logs: storedValue(STORE_PROMPTS_FIELD_NAME) ?? false,
      ...Object.fromEntries(
        OPTIONAL_FIELDS.map((field) => {
          const stored = storedValue(field.name);
          return [field.name, stored === null || stored === undefined ? "" : String(stored)];
        }),
      ),
      maximum_spend_logs_cleanup_cron: typeof storedCron === "string" ? storedCron : buildCleanupCron(schedule),
      maximum_spend_logs_cleanup_timezone:
        typeof storedValue(GeneralSettingsFieldName.MAXIMUM_SPEND_LOGS_CLEANUP_TIMEZONE) === "string"
          ? String(storedValue(GeneralSettingsFieldName.MAXIMUM_SPEND_LOGS_CLEANUP_TIMEZONE))
          : "Asia/Shanghai",
      maximum_spend_logs_cleanup_archive_enabled:
        storedValue(GeneralSettingsFieldName.MAXIMUM_SPEND_LOGS_CLEANUP_ARCHIVE_ENABLED) === true,
      maximum_spend_logs_cleanup_archive_directory:
        typeof storedValue(GeneralSettingsFieldName.MAXIMUM_SPEND_LOGS_CLEANUP_ARCHIVE_DIRECTORY) === "string"
          ? String(storedValue(GeneralSettingsFieldName.MAXIMUM_SPEND_LOGS_CLEANUP_ARCHIVE_DIRECTORY))
          : "",
      maximum_spend_logs_cleanup_archive_include_code_audit:
        storedValue(GeneralSettingsFieldName.MAXIMUM_SPEND_LOGS_CLEANUP_ARCHIVE_INCLUDE_CODE_AUDIT) !== false,
      cleanup_frequency: schedule.frequency,
      cleanup_time: schedule.time,
      cleanup_weekday: schedule.weekday,
      cleanup_day_of_month: schedule.dayOfMonth,
      cleanup_custom_cron: schedule.customCron,
    } as LoggingSettingsFormValues;
  }, [storedValue]);

  // Resolves to the field name when clearing it failed, or null when it worked.
  const clearStoredField = (fieldName: GeneralSettingsFieldName) =>
    new Promise<GeneralSettingsFieldName | null>((resolve) => {
      let failed = false;
      deleteField(
        { config_type: ConfigType.GENERAL_SETTINGS, field_name: fieldName },
        {
          onError: () => {
            failed = true;
          },
          onSettled: () => resolve(failed ? fieldName : null),
        },
      );
    });

  // Clearing a field rewrites the whole stored general_settings object server
  // side, so these must run one at a time: in parallel the last write back wins
  // and silently restores the fields the earlier ones just cleared.
  const clearStoredFieldsInSequence = async (
    fieldNames: readonly GeneralSettingsFieldName[],
  ): Promise<readonly GeneralSettingsFieldName[]> => {
    const failed: GeneralSettingsFieldName[] = [];
    for (const fieldName of fieldNames) {
      const failure = await clearStoredField(fieldName);
      if (failure !== null) {
        failed.push(failure);
      }
    }
    return failed;
  };

  const handleFormSubmit = (formValues: LoggingSettingsFormValues) => {
    const updateParams = buildUpdateParams(formValues);
    const submitUpdate = () =>
      mutate(updateParams, {
        onSuccess: () => toast.success(t("adminPanel.loggingSettings.toasts.updated")),
        onError: (error) =>
          toast.fromError(t("adminPanel.loggingSettings.toasts.saveFailed", { error: parseErrorMessage(error) })),
      });

    const fieldsToClear = omittedFieldNames(updateParams, isStored);
    if (fieldsToClear.length === 0) {
      submitUpdate();
      return;
    }

    void clearStoredFieldsInSequence(fieldsToClear).then((failed) => {
      if (failed.length > 0) {
        // Reporting an unqualified success here would tell the admin a setting
        // was reset to its default while the old value is still in force.
        toast.fromError(t("adminPanel.loggingSettings.toasts.clearFailed", { fields: failed.join(", ") }));
        return;
      }
      submitUpdate();
    });
  };

  return (
    <Card>
      <CardHeader className="border-b">
        <CardTitle>{t("adminPanel.loggingSettings.title")}</CardTitle>
      </CardHeader>
      <CardContent>
        <div className="flex w-full flex-col gap-6">
          <p className="mb-0 text-muted-foreground">{t("adminPanel.loggingSettings.description")}</p>

          {isLoadingConfig ? (
            <div className="flex flex-col gap-3">
              <Skeleton className="h-4 w-2/5" />
              <Skeleton className="h-4 w-full" />
              <Skeleton className="h-4 w-full" />
              <Skeleton className="h-4 w-full" />
              <Skeleton className="h-4 w-3/5" />
            </div>
          ) : (
            <LoggingSettingsForm
              initialValues={initialValues}
              describeField={describeField}
              isSaving={isPending || isDeletingField}
              isRunningNow={isRunningNow}
              onSubmit={handleFormSubmit}
              onRunNow={() =>
                runCleanupNow(undefined, {
                  onSuccess: () => toast.success(t("adminPanel.loggingSettings.archive.runStarted")),
                  onError: (error) =>
                    toast.fromError(
                      t("adminPanel.loggingSettings.archive.runFailed", {
                        error: parseErrorMessage(error),
                      }),
                    ),
                })
              }
            />
          )}
        </div>
      </CardContent>
    </Card>
  );
};

export default LoggingSettings;
