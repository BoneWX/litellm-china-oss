import { useTranslation } from "react-i18next";
import { Badge } from "@/components/ui/badge";
import { GuardrailModeRows } from "./GuardrailModeDisplay";
import { GuardrailStreamScopeDetail } from "./StreamScopeFields";
import ToolPermissionRulesEditor, { type ToolPermissionConfig } from "./tool_permission/ToolPermissionRulesEditor";

export const GuardrailReadOnlyDetails = ({
  guardrailId,
  guardrailName,
  displayName,
  litellmParams,
  streamScope,
  defaultOn,
  createdAt,
  updatedAt,
  showToolPermission,
  toolPermissionConfig,
}: {
  guardrailId: string;
  guardrailName: string;
  displayName: string;
  litellmParams: {
    mode?: unknown;
    logging_only_scope?: string | null;
    guardrail?: string;
    logging_only_continue_on_input_failure?: boolean | null;
  };
  streamScope: unknown;
  defaultOn: boolean | undefined;
  createdAt: string;
  updatedAt: string;
  showToolPermission: boolean;
  toolPermissionConfig: ToolPermissionConfig;
}) => {
  const { t } = useTranslation();
  return (
    <div className="space-y-4">
      <div>
        <p className="font-medium">{t("guardrails.readOnlyDetails.guardrailId")}</p>
        <div className="font-mono">{guardrailId}</div>
      </div>
      <div>
        <p className="font-medium">{t("guardrails.readOnlyDetails.guardrailName")}</p>
        <div>{guardrailName || t("guardrails.readOnlyDetails.unnamed")}</div>
      </div>
      <div>
        <p className="font-medium">{t("guardrails.readOnlyDetails.provider")}</p>
        <div>{displayName}</div>
      </div>
      <GuardrailModeRows litellmParams={litellmParams} />
      <GuardrailStreamScopeDetail raw={streamScope} />
      <div>
        <p className="font-medium">{t("guardrails.readOnlyDetails.defaultOn")}</p>
        <Badge variant={defaultOn ? "secondary" : "outline"}>
          {defaultOn ? t("guardrails.readOnlyDetails.yes") : t("guardrails.readOnlyDetails.no")}
        </Badge>
      </div>
      <div>
        <p className="font-medium">{t("guardrails.readOnlyDetails.createdAt")}</p>
        <div>{createdAt}</div>
      </div>
      <div>
        <p className="font-medium">{t("guardrails.readOnlyDetails.lastUpdated")}</p>
        <div>{updatedAt}</div>
      </div>
      {showToolPermission && <ToolPermissionRulesEditor value={toolPermissionConfig} disabled />}
    </div>
  );
};
