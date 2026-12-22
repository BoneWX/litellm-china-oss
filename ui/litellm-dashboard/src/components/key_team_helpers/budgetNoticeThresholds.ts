export const TEAM_BUDGET_NOTICE_THRESHOLDS_KEY = "key_budget_notice_thresholds";
export const TEAM_KEY_BUDGET_NOTICE_PERIOD_KEY = "key_budget_notice_period";
export const KEY_BUDGET_NOTICE_THRESHOLDS_KEY = "budget_notice_thresholds";
export const INHERIT_TEAM_BUDGET_NOTICE_KEY = "inherit_team_budget_notice";
export const BUDGET_NOTICE_EVENT_CODE = "notice";
export const MAX_BUDGET_NOTICE_THRESHOLDS = 20;
export const MAX_BUDGET_NOTICE_CONTENT_LENGTH = 120;

export interface BudgetNoticeThreshold {
  readonly amount: number;
  readonly content: string;
}

export interface BudgetNoticeThresholdRow {
  readonly amount: number | string | null | undefined;
  readonly content: string;
}

export type BudgetNoticeSource = "team" | "key" | "none";
export type TeamKeyBudgetNoticePeriod = "monthly";

export interface EffectiveBudgetNoticeSettings {
  readonly inheritTeamDefault: boolean;
  readonly source: BudgetNoticeSource;
  readonly thresholds: readonly BudgetNoticeThreshold[];
}

type MetadataRecord = Readonly<Record<string, unknown>> | null | undefined;
const INVALID_NOTICE_CONTENT_CODE_POINTS: ReadonlySet<number> = new Set([0x7f, 0x2028, 0x2029]);

const normalizeThresholdNumber = (value: unknown): number | null => {
  if (value === null || value === undefined || value === "") return null;
  const parsed = typeof value === "number" ? value : Number(value);
  return Number.isFinite(parsed) && parsed > 0 ? parsed : null;
};

const invalidNoticeContentCharacter = (character: string): boolean => {
  const codePoint = character.codePointAt(0) ?? 0;
  return codePoint < 32 || INVALID_NOTICE_CONTENT_CODE_POINTS.has(codePoint);
};

const stripInvalidNoticeContentCharacters = (value: string): string =>
  Array.from(value)
    .filter((character) => !invalidNoticeContentCharacter(character))
    .join("");

export const sanitizeBudgetNoticeContentInput = (value: unknown): string => {
  if (typeof value !== "string") return "";
  return Array.from(stripInvalidNoticeContentCharacters(value)).slice(0, MAX_BUDGET_NOTICE_CONTENT_LENGTH).join("");
};

export const normalizeBudgetNoticeContent = (value: unknown): string => {
  if (typeof value !== "string") return "";
  const normalized = stripInvalidNoticeContentCharacters(value).trim();
  return Array.from(normalized).slice(0, MAX_BUDGET_NOTICE_CONTENT_LENGTH).join("");
};

const readThresholdInput = (value: unknown): { amount: number | null; content: string } => {
  if (typeof value === "object" && value !== null && !Array.isArray(value)) {
    const record = value as Record<string, unknown>;
    return {
      amount: normalizeThresholdNumber(record.amount),
      content: normalizeBudgetNoticeContent(record.content),
    };
  }
  return { amount: normalizeThresholdNumber(value), content: "" };
};

export const normalizeBudgetNoticeThresholds = (values: unknown): BudgetNoticeThreshold[] => {
  if (!Array.isArray(values)) return [];
  const byAmount = new Map<number, string>();
  for (const value of values) {
    const parsed = readThresholdInput(value);
    if (parsed.amount !== null) {
      byAmount.set(parsed.amount, parsed.content);
    }
  }
  return Array.from(byAmount.entries())
    .map(([amount, content]) => ({ amount, content }))
    .sort((left, right) => left.amount - right.amount)
    .slice(0, MAX_BUDGET_NOTICE_THRESHOLDS);
};

export const readBudgetNoticeThresholds = (metadata: MetadataRecord, key: string): BudgetNoticeThreshold[] =>
  normalizeBudgetNoticeThresholds(metadata?.[key]);

export const readTeamKeyBudgetNoticePeriod = (metadata: MetadataRecord): TeamKeyBudgetNoticePeriod | null =>
  metadata?.[TEAM_KEY_BUDGET_NOTICE_PERIOD_KEY] === "monthly" ? "monthly" : null;

export const budgetNoticeThresholdsToRows = (
  thresholds: readonly BudgetNoticeThreshold[],
): BudgetNoticeThresholdRow[] => thresholds.map(({ amount, content }) => ({ amount, content }));

export const budgetNoticeRowsToThresholds = (rows: readonly BudgetNoticeThresholdRow[]): BudgetNoticeThreshold[] =>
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
  thresholds: readonly BudgetNoticeThresholdRow[],
  noticePeriod: TeamKeyBudgetNoticePeriod | null = null,
): Record<string, unknown> => {
  const next = metadataRecord(metadata);
  const normalized = budgetNoticeRowsToThresholds(thresholds);
  delete next[TEAM_BUDGET_NOTICE_THRESHOLDS_KEY];
  delete next[TEAM_KEY_BUDGET_NOTICE_PERIOD_KEY];
  return {
    ...next,
    ...(normalized.length > 0 ? { [TEAM_BUDGET_NOTICE_THRESHOLDS_KEY]: normalized } : {}),
    ...(noticePeriod === "monthly" ? { [TEAM_KEY_BUDGET_NOTICE_PERIOD_KEY]: noticePeriod } : {}),
  };
};
