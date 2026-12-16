import { $api } from "@/lib/http/api";

import { benchmarksWindow } from "./costOptimizationUtils";
import type { DateRange } from "./useDailyActivityRange";

export { benchmarksWindow } from "./costOptimizationUtils";

export const useAutoRouterBenchmarks = (
  accessToken: string | null,
  range: DateRange,
  apiKey?: string,
  userId?: string,
) =>
  $api.useQuery(
    "get",
    "/auto_router/benchmarks",
    { params: { query: { ...benchmarksWindow(range, new Date()), api_key: apiKey, user_id: userId } } },
    { enabled: Boolean(accessToken && range.from && range.to), retry: false },
  );
