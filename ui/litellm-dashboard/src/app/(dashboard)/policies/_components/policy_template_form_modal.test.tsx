import React from "react";
import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { renderWithProviders } from "@/../tests/test-utils";
import { beforeEach, describe, expect, it, vi } from "vitest";
import * as networking from "@/components/networking";
import PolicyTemplateFormModal from "./PolicyTemplateFormModal";

vi.mock("@/components/networking");

const existingPolicies = [
  {
    policy_id: "p1",
    policy_name: "base-policy",
    inherit: null,
    description: null,
    guardrails_add: ["guard-a"],
    guardrails_remove: [],
    condition: null,
  },
];

const availableGuardrails = [
  { guardrail_id: "g1", guardrail_name: "guard-a" },
  { guardrail_id: "g2", guardrail_name: "guard-b" },
] as never;

const defaultProps = {
  visible: true,
  existingPolicies,
  availableGuardrails,
  knownTags: ["PII Protection"],
  accessToken: "test-token",
  onClose: vi.fn(),
  onSuccess: vi.fn(),
};

describe("PolicyTemplateFormModal", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(networking.createPolicyTemplate).mockResolvedValue({});
    vi.mocked(networking.updatePolicyTemplate).mockResolvedValue({});
    vi.mocked(networking.modelHubCall).mockResolvedValue({ data: [{ model_group: "gpt-5.1" }] });
    vi.mocked(networking.suggestPolicyTemplateCategories).mockResolvedValue({
      categories: ["PII Protection", "国内合规"],
      reused_categories: ["PII Protection"],
      new_categories: ["国内合规"],
      reason: "Matches PII protection and adds domestic compliance",
    });
  });

  it("creates a simple custom template with metadata and policy configuration", async () => {
    const user = userEvent.setup();
    renderWithProviders(<PolicyTemplateFormModal {...defaultProps} />);

    await user.type(screen.getByLabelText("Template Name"), "Domestic PII");
    await user.type(screen.getByLabelText("Description"), "Protect domestic identifiers");
    await user.type(screen.getByLabelText("Example Prompts"), "My ID is 123");
    await user.click(screen.getByRole("button", { name: "Create Template" }));

    await waitFor(() => {
      expect(networking.createPolicyTemplate).toHaveBeenCalledTimes(1);
    });
    expect(networking.createPolicyTemplate).toHaveBeenCalledWith("test-token", {
      template_name: "Domestic PII",
      description: "Protect domestic identifiers",
      tags: [],
      example_sentences: ["My ID is 123"],
      inherit: undefined,
      guardrails_add: [],
      guardrails_remove: [],
      condition: undefined,
      pipeline: null,
    });
    expect(defaultProps.onSuccess).toHaveBeenCalled();
    expect(defaultProps.onClose).toHaveBeenCalled();
  });

  it("updates an existing custom template using its raw database id", async () => {
    const user = userEvent.setup();
    const template = {
      id: "custom:template-uuid",
      title: "Existing Template",
      description: "Existing description",
      guardrails: ["guard-a"],
      tags: ["PII Protection"],
      source: "custom" as const,
      editable: true,
      templateData: {
        inherit: "base-policy",
        description: "Existing description",
        guardrails_add: ["guard-a"],
        guardrails_remove: [],
        condition: null,
      },
    };
    renderWithProviders(<PolicyTemplateFormModal {...defaultProps} template={template} />);

    const nameInput = await screen.findByLabelText("Template Name");
    await user.clear(nameInput);
    await user.type(nameInput, "Renamed Template");
    await user.click(screen.getByRole("button", { name: "Update Template" }));

    await waitFor(() => {
      expect(networking.updatePolicyTemplate).toHaveBeenCalledTimes(1);
    });
    expect(networking.updatePolicyTemplate).toHaveBeenCalledWith(
      "test-token",
      "template-uuid",
      expect.objectContaining({
        template_name: "Renamed Template",
        inherit: "base-policy",
        guardrails_add: ["guard-a"],
        tags: ["PII Protection"],
        pipeline: null,
      }),
    );
  });

  it("preserves flow pipeline configuration when updating a flow template", async () => {
    const user = userEvent.setup();
    const pipeline = {
      mode: "post_call" as const,
      steps: [
        {
          guardrail: "guard-b",
          on_pass: "next" as const,
          on_fail: "block" as const,
          pass_data: true,
        },
      ],
    };
    const template = {
      id: "custom:flow-template",
      title: "Flow Template",
      description: "Pipeline template",
      guardrails: ["guard-b"],
      tags: [],
      source: "custom" as const,
      editable: true,
      templateData: {
        description: "Pipeline template",
        guardrails_add: ["guard-b"],
        guardrails_remove: [],
        pipeline,
      },
    };
    renderWithProviders(<PolicyTemplateFormModal {...defaultProps} template={template} />);

    await user.click(await screen.findByRole("button", { name: "Update Template" }));

    await waitFor(() => {
      expect(networking.updatePolicyTemplate).toHaveBeenCalledTimes(1);
    });
    expect(networking.updatePolicyTemplate).toHaveBeenCalledWith(
      "test-token",
      "flow-template",
      expect.objectContaining({
        guardrails_add: ["guard-b"],
        guardrails_remove: [],
        pipeline,
      }),
    );
  });

  it("applies AI-recommended categories before creating a template", async () => {
    const user = userEvent.setup();
    renderWithProviders(<PolicyTemplateFormModal {...defaultProps} />);

    await user.type(screen.getByLabelText("Template Name"), "Domestic PII");
    await user.click(screen.getByRole("button", { name: "AI Suggest Categories" }));
    await waitFor(() => {
      expect(networking.modelHubCall).toHaveBeenCalledWith("test-token");
    });

    await waitFor(() => {
      expect(screen.getByRole("button", { name: "Suggest Categories" })).toBeEnabled();
    });
    await user.click(screen.getByRole("button", { name: "Suggest Categories" }));
    await user.click(await screen.findByRole("button", { name: "Apply Suggestion" }));
    await user.click(screen.getByRole("button", { name: "Create Template" }));

    await waitFor(() => {
      expect(networking.createPolicyTemplate).toHaveBeenCalledTimes(1);
    });
    expect(networking.createPolicyTemplate).toHaveBeenCalledWith(
      "test-token",
      expect.objectContaining({
        template_name: "Domestic PII",
        tags: ["PII Protection", "国内合规"],
      }),
    );
  });
});
