# Code Audit Guardrail

This example adds two independent guardrails for user-submitted or model-generated content.

The code audit guardrail:

- detects code in request and response text
- flags dynamic execution, shell execution, unsafe deserialization, disabled TLS verification, and common SQL injection patterns
- lets the main model continue the actual audit

The secret redaction guardrail:

- detects common credential formats
- replaces them with typed redaction markers before the model continues
- records the credential type without storing the credential value in the finding

These guardrails are safety layers. They do not replace Semgrep, CodeQL, SonarQube, or another repository-aware scanner.

## Use the dashboard

Open Guardrail Garden and add Code Audit and Secret Redaction as independent guardrails.

Set Code Audit to pre_call and post_call. Use flag mode when the model should inspect risky code. Use Secret Redaction when credentials must be removed before model access.

Enable Default On if every request should pass through the selected guardrail.

## Use configuration

Copy the `guardrails` section from `config.example.yaml` into the proxy configuration.

Restart the proxy after changing configuration.

Code Audit findings appear in Observability > Audit > Code Audit. Secret Redaction records appear in Guardrails Monitor and request metadata.

## Storage

Code Audit results are stored independently from request logs:

- `LiteLLM_CodeAuditRun` stores one summary row per request and guardrail.
- `LiteLLM_CodeAuditFinding` stores one row per rule and location.
- Each new finding stores bounded locator evidence: message/content indexes, character offsets, line and column,
  occurrence count, and a masked excerpt. Multiple matches of the same rule in one content block are aggregated.
- `CodeAuditWriter` persists results from the post-request logging callback.
- The Code Audit page queries `/code-audit/overview`, `/code-audit/runs`, and `/code-audit/runs/{request_id}`.
- Audit details include the user, team and API-key aliases captured with the finding.
- Request details use `request_id` only as an optional link to the original request log.
- If spend-log retention has removed that request, audit details still open and explain that the original request body is unavailable.

The writer stores rule metadata and bounded masked excerpts around matched text. It does not copy the whole
request body or secret values into the audit tables. Existing findings created before locator evidence was added
remain readable without those fields.

Historical findings already stored in `LiteLLM_SpendLogs.metadata` are not backfilled automatically. New requests populate the independent audit tables immediately after deployment.

Set `maximum_code_audit_retention_period` in general settings to retain audit evidence independently of
`maximum_spend_logs_retention_period`. For example, spend logs can be kept for 7 days while audit evidence is
kept for 180 days. Leaving the code-audit setting unset retains audit evidence indefinitely.

## Archive before deletion

The cleanup schedule is controlled by `maximum_spend_logs_cleanup_cron` and interpreted in
`maximum_spend_logs_cleanup_timezone`. Enable `maximum_spend_logs_cleanup_archive_enabled` to write expired
rows to CSV.GZIP before the same rows are deleted. `maximum_spend_logs_cleanup_archive_directory` must be
mounted into the LiteLLM container.

The dashboard exposes daily, weekly, and monthly schedules. They are stored as standard five-field cron
expressions, for example `30 3 * * *` (daily), `30 3 * * 5` (Friday), and `30 3 1 * *` (first day of month).

For a host path such as `/opt/litellm/backups`, mount it at the same path or under the archive root configured
with `LITELLM_LOG_ARCHIVE_ROOT`. The default root is `/opt/litellm/backups`.

One cleanup run uses one actual-data date-range directory per table and writes every batch into that directory
with a unique file name:

```text
/opt/litellm/backups/cleanup/
  20260812-20260902/
    run_...__code_audit_runs__batch_000001.csv.gz
    run_...__code_audit_runs__batch_000001__code_audit_findings.csv.gz
    run_...__code_audit_runs__batch_000001.manifest.json
    run_...__code_audit_runs__batch_000002.csv.gz
    run_...__code_audit_runs__batch_000002__code_audit_findings.csv.gz
    run_...__code_audit_runs__batch_000002.manifest.json
```

Each batch has a SHA256 manifest containing the overall date range, the batch's exact time bounds, timezone,
tables and archived files. The matching rows are deleted only after every archive file and the manifest are
durable. A failed batch is not deleted through a fallback path.

The manual `POST /config/cleanup/run-now` endpoint starts the same cleanup in the background and uses the saved
settings. It is restricted to Proxy Admins and performs actual retention deletion, not archive-only export.
Set `maximum_spend_logs_cleanup_archive_include_code_audit: true` to include audit runs and findings.

PostgreSQL `DELETE` does not shrink table files. `pg_total_relation_size()` remaining flat after cleanup is
expected; monitor `n_dead_tup` and free disk space, and use a maintenance-window `VACUUM FULL` or `pg_repack`
when physical shrink is required.

## Add a real audit service

For repository-wide or high-confidence findings, connect a dedicated audit service in front of the model or extend the Code Audit rule engine with deterministic scanner output.

Internal addresses are blocked by URL validation by default. Add the audit host to `litellm_settings.user_url_allowed_hosts` only after reviewing the trust boundary.
