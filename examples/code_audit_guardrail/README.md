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

## Add a real audit service

For repository-wide or high-confidence findings, connect a dedicated audit service in front of the model or extend the Code Audit rule engine with deterministic scanner output.

Internal addresses are blocked by URL validation by default. Add the audit host to `litellm_settings.user_url_allowed_hosts` only after reviewing the trust boundary.
