import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import GuardrailDetailView from "./guardrail_garden_detail";
import type { GuardrailCardInfo } from "./guardrail_garden_data";

vi.mock("./add_guardrail_form", () => ({ default: () => null }));

const makeCard = (overrides: Partial<GuardrailCardInfo> = {}): GuardrailCardInfo => ({
  id: "cf_denied_financial",
  name: "Denied Financial Advice",
  description: "Content filter guardrail.",
  category: "litellm",
  logo: "/_next/static/media/litellm_monogram.svg",
  tags: ["Content Category"],
  ...overrides,
});

const renderDetail = (card: GuardrailCardInfo) =>
  render(<GuardrailDetailView card={card} onBack={vi.fn()} accessToken={null} onGuardrailCreated={vi.fn()} />);

describe("GuardrailDetailView logo", () => {
  it("renders the card logo through the shared Logo component with the bundled src", () => {
    renderDetail(makeCard());
    expect(screen.getByAltText("Denied Financial Advice logo")).toHaveAttribute(
      "src",
      "/_next/static/media/litellm_monogram.svg",
    );
  });

  it("falls back to a letter avatar when the card has no logo", () => {
    renderDetail(makeCard({ logo: "" }));
    expect(screen.queryByAltText("Denied Financial Advice logo")).not.toBeInTheDocument();
    expect(screen.getByText("D")).toBeInTheDocument();
  });
});

describe("GuardrailDetailView content filter card", () => {
  it("labels a content filter card as a built-in LiteLLM guardrail", () => {
    renderDetail(makeCard());

    expect(screen.getByRole("row", { name: "Provider LiteLLM Content Filter" })).toBeInTheDocument();
    expect(screen.getByRole("row", { name: "Cost ￥0 / request" })).toBeInTheDocument();
    expect(screen.getByRole("row", { name: "External Dependencies None" })).toBeInTheDocument();
  });
});
