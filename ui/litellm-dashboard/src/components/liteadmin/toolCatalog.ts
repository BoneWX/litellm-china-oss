import type { AriaAccess } from "./operations";

export type AriaToolOrigin = "builtin" | "custom";
export type AriaToolMode = "read" | "write" | "delete";
export type AriaToolAvailability = "user" | "global" | "admin";

export interface AriaToolCatalogEntry {
  name: string;
  group: string;
  description: string;
  origin: AriaToolOrigin;
  mode: AriaToolMode;
  availability: AriaToolAvailability;
  requiresLicense?: boolean;
}

export const ARIA_TOOL_CATALOG: readonly AriaToolCatalogEntry[] = [
  {
    name: "render_usage_chart",
    group: "Usage",
    description: "Render a chart from a usage lookup already completed in the current turn.",
    origin: "builtin",
    mode: "read",
    availability: "user",
  },
  {
    name: "get_usage_data",
    group: "Usage",
    description: "View dated usage totals, daily trends and top models, providers and keys.",
    origin: "builtin",
    mode: "read",
    availability: "user",
  },
  {
    name: "get_team_usage_data",
    group: "Usage",
    description: "View dated usage across teams, including model and provider breakdowns.",
    origin: "builtin",
    mode: "read",
    availability: "global",
  },
  {
    name: "get_tag_usage_data",
    group: "Usage",
    description: "View dated usage grouped by request tags.",
    origin: "builtin",
    mode: "read",
    availability: "global",
  },
  {
    name: "keys_list",
    group: "Virtual keys",
    description: "List virtual keys with pagination, search and team or user filters.",
    origin: "builtin",
    mode: "read",
    availability: "admin",
  },
  {
    name: "key_info",
    group: "Virtual keys",
    description: "View one virtual key and its policy.",
    origin: "builtin",
    mode: "read",
    availability: "admin",
  },
  {
    name: "key_create",
    group: "Virtual keys",
    description: "Create a virtual key after administrator review.",
    origin: "builtin",
    mode: "write",
    availability: "admin",
  },
  {
    name: "key_update",
    group: "Virtual keys",
    description: "Update a virtual key after administrator review.",
    origin: "builtin",
    mode: "write",
    availability: "admin",
  },
  {
    name: "key_detach_from_team",
    group: "Virtual keys",
    description: "Remove a key from its team without deleting the key.",
    origin: "builtin",
    mode: "write",
    availability: "admin",
  },
  {
    name: "key_delete",
    group: "Virtual keys",
    description: "Delete virtual keys after administrator review.",
    origin: "builtin",
    mode: "delete",
    availability: "admin",
  },
  {
    name: "key_block",
    group: "Virtual keys",
    description: "Block a virtual key after administrator review.",
    origin: "builtin",
    mode: "write",
    availability: "admin",
  },
  {
    name: "key_unblock",
    group: "Virtual keys",
    description: "Unblock a virtual key after administrator review.",
    origin: "builtin",
    mode: "write",
    availability: "admin",
  },
  {
    name: "teams_list",
    group: "Teams",
    description: "List teams with pagination, search and organization filtering.",
    origin: "builtin",
    mode: "read",
    availability: "admin",
  },
  {
    name: "team_info",
    group: "Teams",
    description: "View a team, its policy and its members.",
    origin: "builtin",
    mode: "read",
    availability: "admin",
  },
  {
    name: "team_create",
    group: "Teams",
    description: "Create a team after administrator review.",
    origin: "builtin",
    mode: "write",
    availability: "admin",
  },
  {
    name: "team_update",
    group: "Teams",
    description: "Update a team after administrator review.",
    origin: "builtin",
    mode: "write",
    availability: "admin",
  },
  {
    name: "team_delete",
    group: "Teams",
    description: "Delete teams after administrator review.",
    origin: "builtin",
    mode: "delete",
    availability: "admin",
  },
  {
    name: "team_member_add",
    group: "Teams",
    description: "Add a member to a team after administrator review.",
    origin: "builtin",
    mode: "write",
    availability: "admin",
  },
  {
    name: "team_member_update",
    group: "Teams",
    description: "Update a team member after administrator review.",
    origin: "builtin",
    mode: "write",
    availability: "admin",
  },
  {
    name: "team_member_delete",
    group: "Teams",
    description: "Remove a team member after administrator review.",
    origin: "builtin",
    mode: "delete",
    availability: "admin",
  },
  {
    name: "users_list",
    group: "Users",
    description: "List users with pagination and search.",
    origin: "builtin",
    mode: "read",
    availability: "admin",
  },
  {
    name: "user_info",
    group: "Users",
    description: "View a user and their policy.",
    origin: "builtin",
    mode: "read",
    availability: "admin",
  },
  {
    name: "user_create",
    group: "Users",
    description: "Create a user without a key after administrator review.",
    origin: "builtin",
    mode: "write",
    availability: "admin",
  },
  {
    name: "user_update",
    group: "Users",
    description: "Update a user after administrator review.",
    origin: "builtin",
    mode: "write",
    availability: "admin",
  },
  {
    name: "user_delete",
    group: "Users",
    description: "Delete users after administrator review.",
    origin: "builtin",
    mode: "delete",
    availability: "admin",
  },
  {
    name: "budgets_list",
    group: "Budgets",
    description: "List budgets with pagination and search.",
    origin: "builtin",
    mode: "read",
    availability: "admin",
  },
  {
    name: "budget_info",
    group: "Budgets",
    description: "View one or more budgets.",
    origin: "builtin",
    mode: "read",
    availability: "admin",
  },
  {
    name: "budget_create",
    group: "Budgets",
    description: "Create a budget after administrator review.",
    origin: "builtin",
    mode: "write",
    availability: "admin",
  },
  {
    name: "budget_update",
    group: "Budgets",
    description: "Update a budget after administrator review.",
    origin: "builtin",
    mode: "write",
    availability: "admin",
  },
  {
    name: "budget_delete",
    group: "Budgets",
    description: "Delete a budget after administrator review.",
    origin: "builtin",
    mode: "delete",
    availability: "admin",
  },
  {
    name: "spend_report",
    group: "Spending",
    description: "View enterprise spend grouped by team, customer or API key.",
    origin: "builtin",
    mode: "read",
    availability: "admin",
    requiresLicense: true,
  },
  {
    name: "team_spend_report",
    group: "Spending",
    description: "View enterprise spend for a team by model and key.",
    origin: "builtin",
    mode: "read",
    availability: "admin",
    requiresLicense: true,
  },
  {
    name: "key_spend_report",
    group: "Spending",
    description: "View enterprise spend for a key by model.",
    origin: "builtin",
    mode: "read",
    availability: "admin",
    requiresLicense: true,
  },
  {
    name: "request_logs",
    group: "Request logs",
    description: "List request cost, tokens, timing, status and cache metadata without prompts or responses.",
    origin: "builtin",
    mode: "read",
    availability: "admin",
  },
  {
    name: "analyze_user_spend_anomalies",
    group: "Cost analysis",
    description:
      "Analyze one user's spending against the preceding period using aggregates and bounded request metadata.",
    origin: "custom",
    mode: "read",
    availability: "admin",
  },
  {
    name: "get_session_cost_summary",
    group: "Cost analysis",
    description: "Rank costly sessions or inspect one session's token, cache, model, status and cost pattern.",
    origin: "custom",
    mode: "read",
    availability: "admin",
  },
];

const ACCESS_RANK: Readonly<Record<AriaToolAvailability, number>> = {
  user: 0,
  global: 1,
  admin: 2,
};

function accessRank(access: AriaAccess): number {
  if (access.mode === "admin") return ACCESS_RANK.admin;
  return access.scope.type === "global" ? ACCESS_RANK.global : ACCESS_RANK.user;
}

export function getAriaToolCatalog(access: AriaAccess): readonly AriaToolCatalogEntry[] {
  const rank = accessRank(access);
  const licensed = access.mode === "admin" && access.licensed;
  return ARIA_TOOL_CATALOG.filter((tool) => {
    const hasAccess = ACCESS_RANK[tool.availability] <= rank;
    const hasLicense = !tool.requiresLicense || licensed;
    return hasAccess && hasLicense;
  });
}
