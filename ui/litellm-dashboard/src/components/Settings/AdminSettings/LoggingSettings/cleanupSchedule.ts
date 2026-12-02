export type CleanupFrequency = "daily" | "weekly" | "monthly" | "custom";

export interface CleanupSchedule {
  frequency: CleanupFrequency;
  time: string;
  weekday: string;
  dayOfMonth: string;
  customCron: string;
}

export const DEFAULT_CLEANUP_SCHEDULE: CleanupSchedule = {
  frequency: "daily",
  time: "03:30",
  weekday: "1",
  dayOfMonth: "1",
  customCron: "30 3 * * *",
};

const parseInteger = (value: string): number | null => {
  if (!/^\d+$/.test(value)) return null;
  return Number(value);
};

export function parseCleanupCron(cron: string | null | undefined): CleanupSchedule {
  if (!cron?.trim()) return DEFAULT_CLEANUP_SCHEDULE;
  const fields = cron.trim().split(/\s+/);
  if (fields.length !== 5) {
    return { ...DEFAULT_CLEANUP_SCHEDULE, frequency: "custom", customCron: cron.trim() };
  }
  const [minuteValue, hourValue, dayOfMonth, month, weekday] = fields;
  const minute = parseInteger(minuteValue);
  const hour = parseInteger(hourValue);
  if (minute === null || hour === null || minute > 59 || hour > 23 || month !== "*") {
    return { ...DEFAULT_CLEANUP_SCHEDULE, frequency: "custom", customCron: cron.trim() };
  }

  const time = `${String(hour).padStart(2, "0")}:${String(minute).padStart(2, "0")}`;
  if (dayOfMonth === "*" && weekday === "*") {
    return { ...DEFAULT_CLEANUP_SCHEDULE, frequency: "daily", time };
  }
  const weekdayNumber = parseInteger(weekday);
  if (dayOfMonth === "*" && weekdayNumber !== null && weekdayNumber >= 0 && weekdayNumber <= 6) {
    return { ...DEFAULT_CLEANUP_SCHEDULE, frequency: "weekly", time, weekday: String(weekdayNumber) };
  }
  const dayNumber = parseInteger(dayOfMonth);
  if (weekday === "*" && dayNumber !== null && dayNumber >= 1 && dayNumber <= 31) {
    return { ...DEFAULT_CLEANUP_SCHEDULE, frequency: "monthly", time, dayOfMonth: String(dayNumber) };
  }
  return { ...DEFAULT_CLEANUP_SCHEDULE, frequency: "custom", customCron: cron.trim() };
}

export function buildCleanupCron(schedule: CleanupSchedule): string {
  if (schedule.frequency === "custom") {
    const cron = schedule.customCron.trim();
    if (!cron) throw new Error("Cron expression is required");
    return cron;
  }
  const [hourText = "3", minuteText = "30"] = schedule.time.split(":");
  const hour = Number(hourText);
  const minute = Number(minuteText);
  if (!Number.isInteger(hour) || !Number.isInteger(minute) || hour < 0 || hour > 23 || minute < 0 || minute > 59) {
    throw new Error("Invalid cleanup time");
  }
  if (schedule.frequency === "weekly") {
    return `${minute} ${hour} * * ${schedule.weekday}`;
  }
  if (schedule.frequency === "monthly") {
    const day = Number(schedule.dayOfMonth);
    if (!Number.isInteger(day) || day < 1 || day > 31) throw new Error("Invalid day of month");
    return `${minute} ${hour} ${day} * *`;
  }
  return `${minute} ${hour} * * *`;
}
