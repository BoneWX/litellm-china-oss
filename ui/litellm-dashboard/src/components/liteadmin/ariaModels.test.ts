import { describe, expect, it, vi } from "vitest";
import { isAriaModelUnavailableError, isSameGatewayOrigin, liteAdminModelsQueryKey } from "./ariaModels";

vi.mock("@/components/networking", () => ({ apiClient: {} }));

describe("Aria model availability", () => {
  it.each([
    Object.assign(
      new Error(
        "404 litellm.NotFoundError: DeepseekException - Not Found. LiteLLM: model group 'claude-deepseek-flash' failed with the error above.",
      ),
      { status: 404 },
    ),
    new Error("404 model group 'missing-model' failed with NotFoundError"),
  ])("recognizes a model-group not-found response", (error) => {
    expect(isAriaModelUnavailableError(error)).toBe(true);
  });

  it.each([
    Object.assign(new Error("404 route not found"), { status: 404 }),
    Object.assign(new Error("model not found due to rate limiting"), { status: 429 }),
    Object.assign(new Error("model group temporarily unavailable"), { status: 503 }),
    new Error("Connection error."),
  ])("does not quarantine unrelated failures", (error) => {
    expect(isAriaModelUnavailableError(error)).toBe(false);
  });

  it("builds a stable cache key for the selected gateway and credential", () => {
    expect(liteAdminModelsQueryKey("token", "https://gateway.test/root", "https://gateway.test/inference")).toEqual([
      "liteadmin-models",
      "token",
      "https://gateway.test/root",
      "https://gateway.test/inference",
    ]);
  });

  it("shares a worker cache only for inference and management URLs on the same origin", () => {
    expect(isSameGatewayOrigin("https://gateway.test/inference", "https://gateway.test/proxy")).toBe(true);
    expect(isSameGatewayOrigin("https://external.test/inference", "https://gateway.test/proxy")).toBe(false);
    expect(isSameGatewayOrigin("not-a-url", "https://gateway.test/proxy")).toBe(false);
  });
});
