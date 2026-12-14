export type GuardrailMode =
  | string
  | string[]
  | { tags?: Record<string, string | string[]>; default?: string | string[] | null };

export interface Guardrail {
  guardrail_id: string;
  guardrail_name: string | null;
  litellm_params: {
    guardrail: string;
    mode: GuardrailMode;
    default_on: boolean;
    [key: string]: any;
  };
  guardrail_info: Record<string, any> | null;
  created_at?: string;
  updated_at?: string;
  guardrail_definition_location: GuardrailDefinitionLocation;
}

export enum GuardrailDefinitionLocation {
  DB = "db",
  CONFIG = "config",
}
