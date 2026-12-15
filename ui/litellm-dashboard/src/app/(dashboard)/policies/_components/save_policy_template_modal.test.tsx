import React from "react";
import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { renderWithProviders } from "@/../tests/test-utils";
import { beforeEach, describe, expect, it, vi } from "vitest";
import * as networking from "@/components/networking";
import SavePolicyTemplateModal from "./SavePolicyTemplateModal";

vi.mock("@/components/networking");

const definition = {
  inherit: "base-policy",
  description: "Policy description",
  guardrails_add: ["guard-a", "guard-b"],
  guardrails_remove: ["guard-c"],
  condition: { model: "gpt-4" },
};

describe("SavePolicyTemplateModal", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(networking.createPolicyTemplate).mockResolvedValue({});
    vi.mocked(networking.modelHubCall).mockResolvedValue({ data: [{ model_group: "gpt-5.1" }] });
    vi.mocked(networking.suggestPolicyTemplateCategories).mockResolvedValue({
      categories: ["PII Protection", "国内合规"],
      reused_categories: ["PII Protection"],
      new_categories: ["国内合规"],
      reason: "Matches PII protection and adds domestic compliance",
    });
  });

  it("saves the current policy definition as a custom template", async () => {
    const onClose = vi.fn();
    const onSuccess = vi.fn();
    const user = userEvent.setup();
    renderWithProviders(
      <SavePolicyTemplateModal
        visible
        accessToken="test-token"
        knownTags={["PII Protection"]}
        defaultName="Support Policy"
        defaultDescription="Policy description"
        definition={definition}
        onClose={onClose}
        onSuccess={onSuccess}
      />,
    );

    await user.type(screen.getByLabelText("Example Prompts"), "Example one{enter}Example two");
    await user.click(screen.getByRole("button", { name: "Save Template" }));

    await waitFor(() => {
      expect(networking.createPolicyTemplate).toHaveBeenCalledTimes(1);
    });
    expect(networking.createPolicyTemplate).toHaveBeenCalledWith("test-token", {
      ...definition,
      template_name: "Support Policy",
      description: "Policy description",
      tags: [],
      example_sentences: ["Example one", "Example two"],
    });
    expect(onSuccess).toHaveBeenCalled();
    expect(onClose).toHaveBeenCalled();
  });

  it("applies AI-recommended categories when saving a policy as a template", async () => {
    const user = userEvent.setup();
    renderWithProviders(
      <SavePolicyTemplateModal
        visible
        accessToken="test-token"
        knownTags={["PII Protection"]}
        defaultName="Support Policy"
        defaultDescription="Policy description"
        definition={definition}
        onClose={vi.fn()}
      />,
    );

    await user.click(screen.getByRole("button", { name: "AI Suggest Categories" }));
    await waitFor(() => {
      expect(screen.getByRole("button", { name: "Suggest Categories" })).toBeEnabled();
    });
    await user.click(screen.getByRole("button", { name: "Suggest Categories" }));
    await user.click(await screen.findByRole("button", { name: "Apply Suggestion" }));
    await user.click(screen.getByRole("button", { name: "Save Template" }));

    await waitFor(() => {
      expect(networking.createPolicyTemplate).toHaveBeenCalledWith(
        "test-token",
        expect.objectContaining({
          tags: ["PII Protection", "国内合规"],
        }),
      );
    });
  });
});
