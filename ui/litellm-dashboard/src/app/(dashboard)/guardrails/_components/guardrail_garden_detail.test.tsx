import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import GuardrailDetailView from "./guardrail_garden_detail";
import type { GuardrailCardInfo } from "./guardrail_garden_data";

vi.mock("./add_guardrail_form", () => ({ default: () => null }));

const makeCard = (overrides: Partial<GuardrailCardInfo> = {}): GuardrailCardInfo => ({
  id: "dm_perplexity",
  name: "Perplexity Decision",
  description: "Decision model guardrail.",
  category: "decision_model",
  logo: "/_next/static/media/litellm_monogram.svg",
  tags: ["Decision Model"],
  ...overrides,
});

const renderDetail = (card: GuardrailCardInfo) =>
  render(<GuardrailDetailView card={card} onBack={vi.fn()} accessToken={null} onGuardrailCreated={vi.fn()} />);

describe("GuardrailDetailView logo", () => {
  it("renders the card logo through the shared Logo component with the bundled src", () => {
    renderDetail(makeCard());
    expect(screen.getByAltText("Perplexity Decision logo")).toHaveAttribute(
      "src",
      "/_next/static/media/litellm_monogram.svg",
    );
  });

  it("falls back to a letter avatar when the card has no logo", () => {
    renderDetail(makeCard({ logo: "" }));
    expect(screen.queryByAltText("Perplexity Decision logo")).not.toBeInTheDocument();
    expect(screen.getByText("P")).toBeInTheDocument();
  });
});

describe("GuardrailDetailView decision model card", () => {
  it("labels a decision model card as a billed Decision Model guardrail", () => {
    renderDetail(makeCard({ id: "dm_perplexity", name: "Perplexity Decision", category: "decision_model" }));

    expect(screen.getByRole("row", { name: "Provider Decision Model" })).toBeInTheDocument();
    expect(
      screen.getByRole("row", { name: "Cost Billed per call by the decision model provider" }),
    ).toBeInTheDocument();
    expect(screen.getAllByText("Decision Model").length).toBeGreaterThanOrEqual(2);
  });
});
