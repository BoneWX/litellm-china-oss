export const TEAM_BUDGET_NOTICE_THRESHOLDS_KEY = "key_budget_notice_thresholds";
export const KEY_BUDGET_NOTICE_THRESHOLDS_KEY = "budget_notice_thresholds";
export const INHERIT_TEAM_BUDGET_NOTICE_KEY = "inherit_team_budget_notice";
export const MAX_BUDGET_NOTICE_THRESHOLDS = 20;

export type BudgetNoticeThresholdInput = number | string | null | undefined;
export type BudgetNoticeThresholdRow = number | null;
export type BudgetNoticeSource = "team" | "key" | "none";

export interface EffectiveBudgetNoticeSettings {
  readonly inheritTeamDefault: boolean;
  readonly source: BudgetNoticeSource;
  readonly thresholds: readonly number[];
}

type MetadataRecord = Readonly<Record<string, unknown>> | null | undefined;

const normalizeThresholdNumber = (value: BudgetNoticeThresholdInput): number | null => {
  if (value === null || value === undefined || value === "") return null;
  const parsed = typeof value === "number" ? value : Number(value);
  return Number.isFinite(parsed) && parsed > 0 ? parsed : null;
};

export const normalizeBudgetNoticeThresholds = (values: unknown): number[] => {
  if (!Array.isArray(values)) return [];
  const normalized = values
    .map((value) => normalizeThresholdNumber(value as BudgetNoticeThresholdInput))
    .filter((value): value is number => value !== null);
  return Array.from(new Set(normalized))
    .sort((left, right) => left - right)
    .slice(0, MAX_BUDGET_NOTICE_THRESHOLDS);
};

export const readBudgetNoticeThresholds = (metadata: MetadataRecord, key: string): number[] =>
  normalizeBudgetNoticeThresholds(metadata?.[key]);

export const budgetNoticeThresholdsToRows = (thresholds: readonly number[]): BudgetNoticeThresholdRow[] => [
  ...thresholds,
];

export const budgetNoticeRowsToThresholds = (rows: readonly BudgetNoticeThresholdInput[]): number[] =>
  normalizeBudgetNoticeThresholds(rows);

export const resolveBudgetNoticeSettings = ({
  keyMetadata,
  teamMetadata,
  hasTeam,
}: {
  readonly keyMetadata: MetadataRecord;
  readonly teamMetadata: MetadataRecord;
  readonly hasTeam: boolean;
}): EffectiveBudgetNoticeSettings => {
  const inheritTeamDefault = hasTeam ? keyMetadata?.[INHERIT_TEAM_BUDGET_NOTICE_KEY] !== false : false;
  if (inheritTeamDefault) {
    const teamThresholds = readBudgetNoticeThresholds(teamMetadata, TEAM_BUDGET_NOTICE_THRESHOLDS_KEY);
    return {
      inheritTeamDefault: true,
      source: teamThresholds.length > 0 ? "team" : "none",
      thresholds: teamThresholds,
    };
  }

  const keyThresholds = readBudgetNoticeThresholds(keyMetadata, KEY_BUDGET_NOTICE_THRESHOLDS_KEY);
  return {
    inheritTeamDefault: false,
    source: keyThresholds.length > 0 ? "key" : "none",
    thresholds: keyThresholds,
  };
};

const metadataRecord = (metadata: MetadataRecord): Record<string, unknown> =>
  metadata && typeof metadata === "object" ? { ...metadata } : {};

export const withTeamBudgetNoticeMetadata = (
  metadata: MetadataRecord,
  thresholds: readonly BudgetNoticeThresholdInput[],
): Record<string, unknown> => {
  const next = metadataRecord(metadata);
  const normalized = normalizeBudgetNoticeThresholds(thresholds);
  delete next[TEAM_BUDGET_NOTICE_THRESHOLDS_KEY];
  return normalized.length > 0 ? { ...next, [TEAM_BUDGET_NOTICE_THRESHOLDS_KEY]: normalized } : next;
};
