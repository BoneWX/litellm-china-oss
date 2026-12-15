import React from "react";
import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { renderWithProviders } from "@/../tests/test-utils";
import { beforeEach, describe, expect, it, vi } from "vitest";
import * as networking from "@/components/networking";
import TemplateCategoryAdvisor from "./TemplateCategoryAdvisor";

vi.mock("@/components/networking");

const defaultProps = {
  accessToken: "test-token",
  templateName: "国内 PII 防护",
  description: "保护身份证号",
  exampleSentences: ["我的身份证号是 123"],
  guardrails: ["pii-masker"],
  currentCategories: ["PII Protection", "自定义"],
  onApplyCategories: vi.fn(),
};

const modelHubResponse = {
  data: [{ model_group: "gpt-5.1" }, { model_group: "qwen-plus" }],
};

const suggestionResponse = {
  categories: ["PII Protection", "国内合规"],
  reused_categories: ["PII Protection"],
  new_categories: ["国内合规"],
  reason: "Matches the existing PII category and adds domestic compliance",
};

const pickModel = async (user: ReturnType<typeof userEvent.setup>) => {
  const combobox = screen.getByRole("combobox");
  await waitFor(() => {
    expect(combobox).toBeEnabled();
  });
  await user.click(combobox);
  const options = await screen.findAllByText("gpt-5.1");
  await user.click(options[options.length - 1]);
};

describe("TemplateCategoryAdvisor", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(networking.modelHubCall).mockResolvedValue(modelHubResponse);
    vi.mocked(networking.suggestPolicyTemplateCategories).mockResolvedValue(suggestionResponse);
  });

  it("requests a recommendation with template context and labels existing and new categories", async () => {
    const user = userEvent.setup();
    renderWithProviders(<TemplateCategoryAdvisor {...defaultProps} />);

    await user.click(screen.getByRole("button", { name: "AI Suggest Categories" }));
    await waitFor(() => {
      expect(networking.modelHubCall).toHaveBeenCalledWith("test-token");
    });
    expect(screen.getByRole("button", { name: "Suggest Categories" })).toBeDisabled();

    await pickModel(user);
    await user.click(screen.getByRole("button", { name: "Suggest Categories" }));

    const expectedRequest = {
      template_name: "国内 PII 防护",
      description: "保护身份证号",
      example_sentences: ["我的身份证号是 123"],
      guardrails: ["pii-masker"],
      model: "gpt-5.1",
    };
    await waitFor(() => {
      expect(networking.suggestPolicyTemplateCategories).toHaveBeenCalledWith("test-token", expectedRequest);
    });

    expect(await screen.findByText("PII Protection")).toBeInTheDocument();
    expect(screen.getByText("国内合规")).toBeInTheDocument();
    expect(screen.getByText("Existing")).toBeInTheDocument();
    expect(screen.getByText("New")).toBeInTheDocument();
    expect(screen.getByText(/Matches the existing PII category/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Apply Suggestion" })).toBeInTheDocument();
  });

  it("merges applied categories with current categories without duplicates", async () => {
    const user = userEvent.setup();
    const onApplyCategories = vi.fn();
    renderWithProviders(<TemplateCategoryAdvisor {...defaultProps} onApplyCategories={onApplyCategories} />);

    await user.click(screen.getByRole("button", { name: "AI Suggest Categories" }));
    await pickModel(user);
    await user.click(screen.getByRole("button", { name: "Suggest Categories" }));
    await user.click(await screen.findByRole("button", { name: "Apply Suggestion" }));

    expect(onApplyCategories).toHaveBeenCalledWith(["PII Protection", "自定义", "国内合规"]);
    expect(screen.queryByRole("button", { name: "Apply Suggestion" })).not.toBeInTheDocument();
  });

  it("shows the error returned when category suggestion fails", async () => {
    const user = userEvent.setup();
    vi.mocked(networking.suggestPolicyTemplateCategories).mockRejectedValue(new Error("model unavailable"));
    renderWithProviders(<TemplateCategoryAdvisor {...defaultProps} />);

    await user.click(screen.getByRole("button", { name: "AI Suggest Categories" }));
    await pickModel(user);
    await user.click(screen.getByRole("button", { name: "Suggest Categories" }));

    expect(await screen.findByText("model unavailable")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Apply Suggestion" })).not.toBeInTheDocument();
  });
});
