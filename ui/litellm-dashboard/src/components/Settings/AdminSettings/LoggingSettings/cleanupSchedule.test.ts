import { describe, expect, it } from "vitest";

import { buildCleanupCron, parseCleanupCron } from "./cleanupSchedule";

describe("cleanup schedule", () => {
  it.each([
    ["30 3 * * *", "daily", "03:30"],
    ["15 2 * * 5", "weekly", "02:15"],
    ["0 4 12 * *", "monthly", "04:00"],
  ] as const)("parses %s", (cron, frequency, time) => {
    expect(parseCleanupCron(cron)).toMatchObject({ frequency, time });
  });

  it("keeps unsupported cron expressions as custom", () => {
    expect(parseCleanupCron("*/15 * * * *")).toMatchObject({
      frequency: "custom",
      customCron: "*/15 * * * *",
    });
  });

  it.each([
    [{ frequency: "daily", time: "03:30" } as const, "30 3 * * *"],
    [{ frequency: "weekly", time: "02:15", weekday: "5" } as const, "15 2 * * 5"],
    [{ frequency: "monthly", time: "04:00", dayOfMonth: "12" } as const, "0 4 12 * *"],
  ])("builds %j", (partial, expected) => {
    expect(buildCleanupCron({ ...parseCleanupCron(""), ...partial })).toBe(expected);
  });
});
