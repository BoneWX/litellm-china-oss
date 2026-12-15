import React from "react";
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { renderWithProviders, testQueryClient } from "@/../tests/test-utils";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import * as networking from "@/components/networking";
import i18n from "@/i18n/i18n";
import PolicyTemplates from "./policy_templates";

vi.mock("@/components/networking");

vi.mock("@heroicons/react/outline", () => ({
  ShieldCheckIcon: function ShieldCheckIcon() {
    return null;
  },
  ShieldExclamationIcon: function ShieldExclamationIcon() {
    return null;
  },
  BeakerIcon: function BeakerIcon() {
    return null;
  },
  CurrencyDollarIcon: function CurrencyDollarIcon() {
    return null;
  },
  CheckCircleIcon: function CheckCircleIcon() {
    return null;
  },
}));

const makeTemplate = (overrides: any = {}) => ({
  id: "tpl-1",
  title: "Test Template",
  description: "A test template",
  icon: "ShieldCheckIcon",
  iconColor: "text-success",
  iconBg: "bg-success/10",
  guardrails: ["guardrail-a"],
  tags: [],
  complexity: "Low" as const,
  ...overrides,
});

const defaultProps = {
  onUseTemplate: vi.fn(),
  onOpenAiSuggestion: vi.fn(),
  accessToken: "test-token",
  canManageTemplates: true,
};

describe("PolicyTemplates", () => {
  beforeEach(async () => {
    vi.clearAllMocks();
    testQueryClient.clear();
    vi.mocked(networking.getUiSettings).mockResolvedValue({
      values: {
        sync_online_policy_templates: false,
        policy_templates_online_sync_available: true,
      },
      source: {},
    });
    vi.mocked(networking.updateUiSettings).mockResolvedValue({
      message: "UI settings updated successfully",
      status: "success",
      settings: { sync_online_policy_templates: false },
    });
    vi.mocked(networking.deletePolicyTemplate).mockResolvedValue({ message: "deleted" });
    await i18n.changeLanguage("en");
  });

  afterEach(async () => {
    await i18n.changeLanguage("en");
  });

  it("should render the section header after loading", async () => {
    vi.mocked(networking.getPolicyTemplates).mockResolvedValue([]);
    renderWithProviders(<PolicyTemplates {...defaultProps} />);
    expect(await screen.findByText("Policy Templates")).toBeInTheDocument();
  });

  it("should not show the template grid while fetching", () => {
    vi.mocked(networking.getPolicyTemplates).mockReturnValue(new Promise(() => {}));
    renderWithProviders(<PolicyTemplates {...defaultProps} />);
    expect(screen.queryByText("Policy Templates")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /use ai to find templates/i })).not.toBeInTheDocument();
  });

  it("should render a card for each fetched template", async () => {
    const templates = [
      makeTemplate({ title: "Template Alpha" }),
      makeTemplate({ id: "tpl-2", title: "Template Beta" }),
    ];
    vi.mocked(networking.getPolicyTemplates).mockResolvedValue(templates);
    renderWithProviders(<PolicyTemplates {...defaultProps} />);
    expect(await screen.findByText("Template Alpha")).toBeInTheDocument();
    expect(screen.getByText("Template Beta")).toBeInTheDocument();
  });

  it("should call onTemplatesLoaded with the fetched templates after loading", async () => {
    const templates = [makeTemplate()];
    vi.mocked(networking.getPolicyTemplates).mockResolvedValue(templates);
    const onTemplatesLoaded = vi.fn();
    renderWithProviders(<PolicyTemplates {...defaultProps} onTemplatesLoaded={onTemplatesLoaded} />);
    await waitFor(() => {
      expect(onTemplatesLoaded).toHaveBeenCalledWith(templates);
    });
  });

  it("should call onOpenAiSuggestion when the AI suggestion button is clicked", async () => {
    vi.mocked(networking.getPolicyTemplates).mockResolvedValue([]);
    const user = userEvent.setup();
    renderWithProviders(<PolicyTemplates {...defaultProps} />);
    await screen.findByText("Policy Templates");
    await user.click(screen.getByRole("button", { name: /use ai to find templates/i }));
    expect(defaultProps.onOpenAiSuggestion).toHaveBeenCalled();
  });

  it("should update the persisted online template sync setting from the switch", async () => {
    vi.mocked(networking.getPolicyTemplates).mockResolvedValue([]);
    const user = userEvent.setup();
    renderWithProviders(<PolicyTemplates {...defaultProps} />);

    const syncSwitch = await screen.findByRole("switch", { name: /sync online templates/i });
    await waitFor(() => {
      expect(syncSwitch).not.toBeChecked();
    });
    await user.click(syncSwitch);

    await waitFor(() => {
      expect(networking.updateUiSettings).toHaveBeenCalledWith("test-token", {
        sync_online_policy_templates: true,
      });
    });
  });

  it("should disable the online template sync switch for non-admin viewers", async () => {
    vi.mocked(networking.getPolicyTemplates).mockResolvedValue([]);
    renderWithProviders(<PolicyTemplates {...defaultProps} canManageTemplates={false} />);

    const syncSwitch = await screen.findByRole("switch", { name: /sync online templates/i });
    await waitFor(() => {
      expect(syncSwitch).toHaveAttribute("aria-disabled", "true");
    });
    await waitFor(() => {
      expect(networking.getPolicyTemplates).toHaveBeenCalled();
    });
  });

  it("should disable the switch when the proxy config manages online template sync", async () => {
    vi.mocked(networking.getUiSettings).mockResolvedValue({
      values: {
        sync_online_policy_templates: true,
        policy_templates_online_sync_available: true,
      },
      source: { sync_online_policy_templates: "config" },
    });
    vi.mocked(networking.getPolicyTemplates).mockResolvedValue([]);
    renderWithProviders(<PolicyTemplates {...defaultProps} />);

    const syncSwitch = await screen.findByRole("switch", { name: /sync online templates/i });
    await waitFor(() => {
      expect(syncSwitch).toBeChecked();
    });
    await waitFor(() => {
      expect(syncSwitch).toHaveAttribute("aria-disabled", "true");
    });
    await waitFor(() => {
      expect(networking.getPolicyTemplates).toHaveBeenCalled();
    });
  });

  it("should disable the switch when local-only template mode is forced", async () => {
    vi.mocked(networking.getUiSettings).mockResolvedValue({
      values: {
        sync_online_policy_templates: true,
        policy_templates_online_sync_available: false,
      },
      source: {},
    });
    vi.mocked(networking.getPolicyTemplates).mockResolvedValue([]);
    renderWithProviders(<PolicyTemplates {...defaultProps} />);

    const syncSwitch = await screen.findByRole("switch", { name: /sync online templates/i });
    await waitFor(() => {
      expect(syncSwitch).not.toBeChecked();
    });
    await waitFor(() => {
      expect(syncSwitch).toHaveAttribute("aria-disabled", "true");
    });
    await waitFor(() => {
      expect(networking.getPolicyTemplates).toHaveBeenCalled();
    });
  });

  it("should hide template write actions from non-admin viewers", async () => {
    const customTemplate = makeTemplate({
      id: "custom:tpl-viewer",
      title: "Read-only Template",
      source: "custom",
      editable: true,
    });
    vi.mocked(networking.getPolicyTemplates).mockResolvedValue([customTemplate]);
    renderWithProviders(<PolicyTemplates {...defaultProps} canManageTemplates={false} />);

    expect(await screen.findByText("Read-only Template")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Create Template" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Edit template" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Delete template" })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Use Template" })).toBeEnabled();
  });

  it("should disable use when a custom template has invalid references", async () => {
    const invalidTemplate = makeTemplate({
      id: "custom:tpl-invalid",
      title: "Invalid Template",
      source: "custom",
      editable: true,
      usable: false,
      validation_errors: ["guardrails.add: Guardrail 'missing-guardrail' not found"],
    });
    vi.mocked(networking.getPolicyTemplates).mockResolvedValue([invalidTemplate]);
    renderWithProviders(<PolicyTemplates {...defaultProps} />);

    expect(await screen.findByText(/missing-guardrail/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Template Unavailable" })).toBeDisabled();
  });

  it("should refetch when the parent signals that the catalog changed", async () => {
    vi.mocked(networking.getPolicyTemplates).mockResolvedValue([]);
    const { rerender } = renderWithProviders(<PolicyTemplates {...defaultProps} refreshSignal={0} />);
    await waitFor(() => {
      expect(networking.getPolicyTemplates).toHaveBeenCalledTimes(1);
    });

    rerender(<PolicyTemplates {...defaultProps} refreshSignal={1} />);

    await waitFor(() => {
      expect(networking.getPolicyTemplates).toHaveBeenCalledTimes(2);
    });
  });

  it("should render tag filter checkboxes for unique tags across all templates", async () => {
    const templates = [
      makeTemplate({ tags: ["compliance"] }),
      makeTemplate({ id: "tpl-2", tags: ["compliance", "security"] }),
    ];
    vi.mocked(networking.getPolicyTemplates).mockResolvedValue(templates);
    renderWithProviders(<PolicyTemplates {...defaultProps} />);
    expect(await screen.findByRole("checkbox", { name: /compliance/i })).toBeInTheDocument();
    expect(screen.getByRole("checkbox", { name: /security/i })).toBeInTheDocument();
  });

  it("should filter to only matching templates when a tag is selected", async () => {
    const templates = [
      makeTemplate({ id: "tpl-1", title: "Compliance Template", tags: ["compliance"] }),
      makeTemplate({ id: "tpl-2", title: "Security Template", tags: ["security"] }),
    ];
    vi.mocked(networking.getPolicyTemplates).mockResolvedValue(templates);
    const user = userEvent.setup();
    renderWithProviders(<PolicyTemplates {...defaultProps} />);
    await screen.findByText("Compliance Template");
    await user.click(screen.getByRole("checkbox", { name: /compliance/i }));
    expect(screen.getByText("Compliance Template")).toBeInTheDocument();
    expect(screen.queryByText("Security Template")).not.toBeInTheDocument();
  });

  it("should show 'No templates match' when selected tags exclude all templates", async () => {
    const templates = [
      makeTemplate({ id: "tpl-1", title: "Alpha Template", tags: ["alpha"] }),
      makeTemplate({ id: "tpl-2", title: "Beta Template", tags: ["beta"] }),
    ];
    vi.mocked(networking.getPolicyTemplates).mockResolvedValue(templates);
    const user = userEvent.setup();
    renderWithProviders(<PolicyTemplates {...defaultProps} />);
    await screen.findByText("Alpha Template");
    await user.click(screen.getByRole("checkbox", { name: /alpha/i }));
    await user.click(screen.getByRole("checkbox", { name: /beta/i }));
    expect(screen.getByText(/no templates match the selected filters/i)).toBeInTheDocument();
  });

  it("should restore all templates when 'Clear all' is clicked", async () => {
    const templates = [
      makeTemplate({ id: "tpl-1", title: "Alpha Template", tags: ["alpha"] }),
      makeTemplate({ id: "tpl-2", title: "Beta Template", tags: ["beta"] }),
    ];
    vi.mocked(networking.getPolicyTemplates).mockResolvedValue(templates);
    const user = userEvent.setup();
    renderWithProviders(<PolicyTemplates {...defaultProps} />);
    await screen.findByText("Alpha Template");
    await user.click(screen.getByRole("checkbox", { name: /alpha/i }));
    expect(screen.queryByText("Beta Template")).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /clear all/i }));
    expect(screen.getByText("Beta Template")).toBeInTheDocument();
  });

  it("should open the custom template editor from an editable card", async () => {
    const customTemplate = makeTemplate({
      id: "custom:tpl-1",
      title: "My Custom Template",
      source: "custom",
      editable: true,
      templateData: {
        inherit: null,
        description: "Custom description",
        guardrails_add: ["guardrail-a"],
        guardrails_remove: [],
        condition: null,
      },
    });
    vi.mocked(networking.getPolicyTemplates).mockResolvedValue([customTemplate]);
    const user = userEvent.setup();
    renderWithProviders(<PolicyTemplates {...defaultProps} />);

    expect(await screen.findByText("Custom")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Edit template" }));

    expect(await screen.findByText("Edit Custom Template")).toBeInTheDocument();
    expect(screen.getByLabelText("Template Name")).toHaveValue("My Custom Template");
  });

  it("should delete a custom template and refresh the catalog", async () => {
    const customTemplate = makeTemplate({
      id: "custom:tpl-9",
      title: "Delete Me",
      source: "custom",
      editable: true,
    });
    vi.mocked(networking.getPolicyTemplates).mockResolvedValue([customTemplate]);
    const user = userEvent.setup();
    renderWithProviders(<PolicyTemplates {...defaultProps} />);

    await user.click(await screen.findByRole("button", { name: "Delete template" }));
    const dialog = await screen.findByRole("dialog");
    await user.click(within(dialog).getByRole("button", { name: "Delete" }));

    await waitFor(() => {
      expect(networking.deletePolicyTemplate).toHaveBeenCalledWith("test-token", "tpl-9");
    });
    await waitFor(() => {
      expect(networking.getPolicyTemplates).toHaveBeenCalledTimes(2);
    });
  });

  it("should open the create template dialog for proxy admins", async () => {
    vi.mocked(networking.getPolicyTemplates).mockResolvedValue([]);
    const user = userEvent.setup();
    renderWithProviders(<PolicyTemplates {...defaultProps} />);

    await user.click(await screen.findByRole("button", { name: "Create Template" }));

    expect(await screen.findByText("Create Custom Template")).toBeInTheDocument();
  });

  it("should localize catalog content while keeping raw template data for creation", async () => {
    await i18n.changeLanguage("zh-CN");
    const template = makeTemplate({
      id: "advanced-au-pii-protection",
      title: "Advanced PII Protection (Australia)",
      description:
        "Protects Australian-specific identifiers, international employee data, financial information, credentials, protected class information, and industry-specific sensitive data.",
      tags: ["PII Protection", "Australia"],
      complexity: "High",
    });
    vi.mocked(networking.getPolicyTemplates).mockResolvedValue([template]);
    const user = userEvent.setup();
    renderWithProviders(<PolicyTemplates {...defaultProps} />);

    expect(await screen.findByText("高级 PII 保护（澳大利亚）")).toBeInTheDocument();
    expect(
      screen.getByText("保护澳大利亚特有的身份标识、国际员工数据、财务信息、凭据、受保护群体信息以及行业敏感数据。"),
    ).toBeInTheDocument();
    expect(screen.getByText("高复杂度")).toBeInTheDocument();
    expect(screen.getByRole("checkbox", { name: /PII 保护/ })).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "使用模板" }));
    expect(defaultProps.onUseTemplate).toHaveBeenCalledWith(template);
  });

  it("should not fetch templates when accessToken is null", () => {
    renderWithProviders(<PolicyTemplates {...defaultProps} accessToken={null} />);
    expect(networking.getPolicyTemplates).not.toHaveBeenCalled();
  });
});
