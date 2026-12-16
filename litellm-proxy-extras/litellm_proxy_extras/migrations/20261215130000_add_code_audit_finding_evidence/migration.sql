SET LOCAL lock_timeout = '10s';

-- Store bounded, masked locator evidence for code-audit findings.
ALTER TABLE "LiteLLM_CodeAuditFinding"
ADD COLUMN "evidence" JSONB;
