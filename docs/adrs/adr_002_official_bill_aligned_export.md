# ADR 002 - Official bill aligned usage exports

Status: Accepted

## Context

Finance exports daily usage from LiteLLM, but provider bills can differ from the gateway estimate because of pricing tiers, provider-side tools, credits, or billing periods. DeepSeek reports costs by API key name and model, while Zhipu reports multiple billing identities and model codes in one file. The same export must retain gateway request, token, team, key, and user attribution while matching the provider's total cost.

Changing request costs or historical daily spend would make live budgets and limits depend on a finance file that arrives later. It would also replace gateway attribution with an estimate that the gateway cannot reproduce per request.

## Decision

An explicit official-bill-aligned export mode accepts DeepSeek and Zhipu bills in the same request and uses them only as control totals for that response. Gateway daily spend remains the primary allocation basis. For each official model, the export computes one Decimal factor from the filtered official model cost and the gateway spend mapped to that model. When gateway spend is zero but requests exist, tokens become the fallback basis, then request counts when tokens are also unavailable. This keeps older logs with missing provider cost usable without assigning one model's bill to another model. Every team, key, user, and date row keeps its original share within the selected basis. DeepSeek provider tool costs and Zhipu application component costs are allocated across the model targets in proportion to their official model costs. Provider-aligned rows are then merged by the selected export grouping and returned as one XLSX workbook.

The export rounds only after all Decimal calculations, removes zero rows at the configured precision, and assigns the rounding residual to the largest spend row. Gateway request counts, successful and failed requests, and token counts pass through unchanged. The export does not write provider bill rows, adjusted spend, fallback bases, or derived factors to any database table.

## Alternatives Considered

We rejected rewriting individual request costs because provider bills do not identify every gateway request and the gateway cannot infer provider-side cache or tool pricing reliably.

We rejected storing aligned spend in daily spend tables because finance exports must not affect budgets, limits, or live cost tracking.

We rejected recomputing provider prices from token counts because the uploaded bill is the authoritative total and already reflects provider pricing changes and tool charges.

## Consequences

Finance can reproduce the provider total while preserving gateway attribution within each official model. The export depends on the uploaded bills representing the selected date range and on configured billing identities for providers that share one bill across deployments. Provider files may omit natural days with no billed activity, so their row dates only need to fall within the export range.

The export reads the current Router registry to map public model names to their underlying provider model codes for both providers. DeepSeek legacy Flash names remain callable and are billed as Flash by the provider, so they resolve to the same official Flash target. An explicit Zhipu alias map remains available as an override when one public name resolves to multiple official bill models. This keeps deployment-specific naming out of shared billing logic.

Historical logs can contain provider models whose request and token metrics were recorded while spend stayed at zero because pricing was unavailable at request time. Token or request fallback makes those rows visible in the financial export without mutating the source records.

The control-total allocation does not make each individual request's cost match the provider. Per-day totals also remain gateway daily distributions rather than provider daily subtotals. Future per-day or per-request reconciliation needs a separate design.
