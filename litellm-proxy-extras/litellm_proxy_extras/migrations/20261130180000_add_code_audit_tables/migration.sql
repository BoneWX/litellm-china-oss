CREATE TABLE "LiteLLM_CodeAuditRun" (
    "run_id" TEXT NOT NULL,
    "request_id" TEXT NOT NULL,
    "guardrail_id" TEXT,
    "guardrail_name" TEXT NOT NULL,
    "model" TEXT,
    "api_key" TEXT,
    "user_id" TEXT,
    "team_id" TEXT,
    "action" TEXT NOT NULL,
    "audit_status" TEXT NOT NULL,
    "input_type" TEXT NOT NULL DEFAULT 'request',
    "finding_count" INTEGER NOT NULL DEFAULT 0,
    "primary_rule_id" TEXT,
    "primary_severity" TEXT,
    "latency_ms" DOUBLE PRECISION,
    "stream" BOOLEAN,
    "started_at" TIMESTAMP(3) NOT NULL,
    "finished_at" TIMESTAMP(3),
    "created_at" TIMESTAMP(3) NOT NULL DEFAULT CURRENT_TIMESTAMP,

    CONSTRAINT "LiteLLM_CodeAuditRun_pkey" PRIMARY KEY ("run_id")
);

CREATE TABLE "LiteLLM_CodeAuditFinding" (
    "finding_id" TEXT NOT NULL,
    "run_id" TEXT NOT NULL,
    "request_id" TEXT NOT NULL,
    "guardrail_name" TEXT NOT NULL,
    "rule_id" TEXT NOT NULL,
    "severity" TEXT NOT NULL,
    "category" TEXT NOT NULL,
    "location" TEXT NOT NULL DEFAULT '',
    "message" TEXT,
    "created_at" TIMESTAMP(3) NOT NULL DEFAULT CURRENT_TIMESTAMP,

    CONSTRAINT "LiteLLM_CodeAuditFinding_pkey" PRIMARY KEY ("finding_id")
);

CREATE UNIQUE INDEX "LiteLLM_CodeAuditRun_request_id_guardrail_name_key"
ON "LiteLLM_CodeAuditRun"("request_id", "guardrail_name");

CREATE INDEX "LiteLLM_CodeAuditRun_started_at_idx"
ON "LiteLLM_CodeAuditRun"("started_at");

CREATE INDEX "LiteLLM_CodeAuditRun_guardrail_name_started_at_idx"
ON "LiteLLM_CodeAuditRun"("guardrail_name", "started_at");

CREATE INDEX "LiteLLM_CodeAuditRun_audit_status_started_at_idx"
ON "LiteLLM_CodeAuditRun"("audit_status", "started_at");

CREATE INDEX "LiteLLM_CodeAuditRun_team_id_started_at_idx"
ON "LiteLLM_CodeAuditRun"("team_id", "started_at");

CREATE INDEX "LiteLLM_CodeAuditRun_user_id_started_at_idx"
ON "LiteLLM_CodeAuditRun"("user_id", "started_at");

CREATE UNIQUE INDEX "LiteLLM_CodeAuditFinding_run_id_rule_id_location_key"
ON "LiteLLM_CodeAuditFinding"("run_id", "rule_id", "location");

CREATE INDEX "LiteLLM_CodeAuditFinding_request_id_idx"
ON "LiteLLM_CodeAuditFinding"("request_id");

CREATE INDEX "LiteLLM_CodeAuditFinding_created_at_idx"
ON "LiteLLM_CodeAuditFinding"("created_at");

CREATE INDEX "LiteLLM_CodeAuditFinding_guardrail_name_created_at_idx"
ON "LiteLLM_CodeAuditFinding"("guardrail_name", "created_at");

CREATE INDEX "LiteLLM_CodeAuditFinding_rule_id_created_at_idx"
ON "LiteLLM_CodeAuditFinding"("rule_id", "created_at");

CREATE INDEX "LiteLLM_CodeAuditFinding_severity_created_at_idx"
ON "LiteLLM_CodeAuditFinding"("severity", "created_at");

ALTER TABLE "LiteLLM_CodeAuditFinding"
ADD CONSTRAINT "LiteLLM_CodeAuditFinding_run_id_fkey"
FOREIGN KEY ("run_id") REFERENCES "LiteLLM_CodeAuditRun"("run_id")
ON DELETE CASCADE ON UPDATE CASCADE;
