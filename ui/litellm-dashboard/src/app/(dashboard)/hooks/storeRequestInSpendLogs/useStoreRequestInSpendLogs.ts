import { useMutation, UseMutationResult, useQueryClient } from "@tanstack/react-query";
import { apiClient } from "@/components/networking";
import useAuthorized from "../useAuthorized";
import { proxyConfigKeys } from "../proxyConfig/useProxyConfig";

export interface StoreRequestInSpendLogsParams {
  store_prompts_in_spend_logs: boolean;
  maximum_spend_logs_retention_period?: string;
  maximum_code_audit_retention_period?: string;
  maximum_spend_logs_cleanup_cron?: string;
  maximum_spend_logs_cleanup_timezone?: string;
  maximum_spend_logs_cleanup_archive_enabled?: boolean;
  maximum_spend_logs_cleanup_archive_directory?: string;
  maximum_spend_logs_cleanup_archive_include_code_audit?: boolean;
  maximum_spend_logs_cleanup_batch_size?: number;
  maximum_spend_logs_cleanup_max_batches?: number;
  maximum_spend_logs_cleanup_run_budget?: string;
  maximum_spend_logs_cleanup_batch_timeout?: string;
}

export interface StoreRequestInSpendLogsResponse {
  message: string;
}

export const useRunLogCleanupNow = () => {
  const { accessToken } = useAuthorized();
  return useMutation({
    mutationFn: async (): Promise<StoreRequestInSpendLogsResponse> => {
      return apiClient.post<StoreRequestInSpendLogsResponse>("/config/cleanup/run-now", {
        accessToken,
      });
    },
  });
};

const performStoreRequestInSpendLogs = async (
  accessToken: string,
  params: StoreRequestInSpendLogsParams,
): Promise<StoreRequestInSpendLogsResponse> => {
  const { store_prompts_in_spend_logs, ...optionalSettings } = params;

  return apiClient.post<StoreRequestInSpendLogsResponse>("/config/update", {
    accessToken,
    body: {
      general_settings: {
        store_prompts_in_spend_logs,
        ...optionalSettings,
      },
    },
  });
};

export const useStoreRequestInSpendLogs = (): UseMutationResult<
  StoreRequestInSpendLogsResponse,
  Error,
  StoreRequestInSpendLogsParams
> => {
  const { accessToken } = useAuthorized();
  const queryClient = useQueryClient();

  return useMutation<StoreRequestInSpendLogsResponse, Error, StoreRequestInSpendLogsParams>({
    mutationFn: async (params: StoreRequestInSpendLogsParams) => {
      if (!accessToken) {
        throw new Error("Access token is required");
      }
      return await performStoreRequestInSpendLogs(accessToken, params);
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: proxyConfigKeys.all });
    },
  });
};
