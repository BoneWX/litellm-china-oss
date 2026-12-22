import { z } from "zod";
import type { ModelGroup } from "@/components/llm_calls/fetch_models";
import { apiClient } from "@/components/networking";
import { extractProxyErrorMessage } from "@/lib/http/client";

const ariaModelsResponseSchema = z.object({
  enabled: z.boolean(),
  models: z.array(
    z.object({
      model_group: z.string().min(1),
      mode: z.string().nullish(),
      providers: z.array(z.string()).nullish(),
    }),
  ),
});

export interface AriaModelsResponse {
  enabled: boolean;
  models: ModelGroup[];
}

export const liteAdminModelsQueryKey = (accessToken: string, managementBaseUrl: string, inferenceBaseUrl: string) =>
  ["liteadmin-models", accessToken, managementBaseUrl, inferenceBaseUrl] as const;

export function isSameGatewayOrigin(inferenceBaseUrl: string, managementBaseUrl: string): boolean {
  try {
    return new URL(inferenceBaseUrl).origin === new URL(managementBaseUrl).origin;
  } catch {
    return false;
  }
}

export async function fetchAriaModels(accessToken: string, signal: AbortSignal): Promise<AriaModelsResponse> {
  const parsed = ariaModelsResponseSchema.parse(await apiClient.get<unknown>("/aria/models", { accessToken, signal }));
  return {
    enabled: parsed.enabled,
    models: parsed.models.map(({ model_group, mode, providers }) => ({
      model_group,
      ...(mode ? { mode } : {}),
      ...(providers ? { providers } : {}),
    })),
  };
}

export async function reportAriaModelUnavailable(accessToken: string, modelGroup: string): Promise<void> {
  await apiClient.post("/aria/models/report-unavailable", {
    accessToken,
    body: { model_group: modelGroup },
  });
}

function errorStatus(error: unknown): number | null {
  if (error === null || typeof error !== "object") return null;
  if ("status" in error && typeof error.status === "number") return error.status;
  if ("statusCode" in error && typeof error.statusCode === "number") return error.statusCode;
  if ("response" in error && error.response !== null && typeof error.response === "object") {
    if ("status" in error.response && typeof error.response.status === "number") return error.response.status;
  }
  return null;
}

export function isAriaModelUnavailableError(error: unknown): boolean {
  const message = extractProxyErrorMessage(error);
  const normalized = message.toLowerCase();
  const status = errorStatus(error);
  const notFound = status === 404 || /^404\b/.test(normalized) || normalized.includes("notfounderror");
  const modelRelated =
    normalized.includes("model group") ||
    normalized.includes("model_not_found") ||
    normalized.includes("model not found");
  return notFound && modelRelated;
}
