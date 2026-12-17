import moment from "moment";

export interface RelativeTimeOption {
  label: string;
  shortLabel: string;
  settingValue: string;
  getValue: () => { from: Date; to: Date };
}

export type DateMode = "local" | "utc";
type Clock = () => moment.Moment;
type DateFactory = (value: moment.Moment, endOfDay: boolean) => Date;

const toLocalDate = (value: moment.Moment, endOfDay: boolean): Date =>
  (endOfDay ? value.endOf("day") : value.startOf("day")).toDate();

const toUtcCalendarDate = (value: moment.Moment, endOfDay: boolean): Date => {
  const localCarrier = moment(value.format("YYYY-MM-DD"), "YYYY-MM-DD", true);
  return (endOfDay ? localCarrier.endOf("day") : localCarrier.startOf("day")).toDate();
};

const createRelativeTimeOptions = (clock: Clock, toDate: DateFactory): readonly RelativeTimeOption[] => [
  {
    label: "Today",
    shortLabel: "today",
    settingValue: "today",
    getValue: () => {
      const now = clock();
      return { from: toDate(now.clone().startOf("day"), false), to: toDate(now.clone().endOf("day"), true) };
    },
  },
  {
    label: "Last 7 days",
    shortLabel: "7d",
    settingValue: "last_7_days",
    getValue: () => {
      const now = clock();
      return {
        from: toDate(now.clone().subtract(7, "days").startOf("day"), false),
        to: toDate(now.clone().endOf("day"), true),
      };
    },
  },
  {
    label: "Last 30 days",
    shortLabel: "30d",
    settingValue: "last_30_days",
    getValue: () => {
      const now = clock();
      return {
        from: toDate(now.clone().subtract(30, "days").startOf("day"), false),
        to: toDate(now.clone().endOf("day"), true),
      };
    },
  },
  {
    label: "Month to date",
    shortLabel: "MTD",
    settingValue: "month_to_date",
    getValue: () => {
      const now = clock();
      return { from: toDate(now.clone().startOf("month"), false), to: toDate(now.clone().endOf("day"), true) };
    },
  },
  {
    label: "Year to date",
    shortLabel: "YTD",
    settingValue: "year_to_date",
    getValue: () => {
      const now = clock();
      return { from: toDate(now.clone().startOf("year"), false), to: toDate(now.clone().endOf("day"), true) };
    },
  },
];

export const relativeTimeOptions = createRelativeTimeOptions(() => moment(), toLocalDate);

export const utcRelativeTimeOptions = createRelativeTimeOptions(() => moment.utc(), toUtcCalendarDate);

export const relativeTimeOptionsFor = (mode: DateMode): readonly RelativeTimeOption[] =>
  mode === "utc" ? utcRelativeTimeOptions : relativeTimeOptions;

export const relativeTimeRange = (mode: DateMode, shortLabel: string): { from: Date; to: Date } | null =>
  relativeTimeOptionsFor(mode)
    .find((option) => option.shortLabel === shortLabel)
    ?.getValue() ?? null;
