# Requirements traceability

| Requirement | Implementation and verification |
|---|---|
| Auth and profile | Demo token, signup, login, and profile API. Browser tests cover signup, login, and saving and reloading preferences. |
| Commerce | Backend catalog and cart, paise pricing, profile and active-order guardrails, exact checkout preview, high-value approval, and simulated placement. Browser and API tests cover the checkout flow, blocked dishes, explicit budget rejection, stale previews, and expiry. |
| MCP | Authenticated Streamable HTTP server with 15 tools, including the eight mandatory tools. Verified with the MCP SDK client over local HTTP. |
| Genie | Persisted LangGraph conversation and SDK dispatch to the registered authenticated MCP handlers. Integration tests cover clarification, add, quantity, swap, removal, preview, and tracking, with typed confirmation routed to explicit checkout. |
| Guardrails | Backend validates diet, allergens, restaurant availability, city, exact cart total and explicit budget. Cart and profile changes invalidate previews. Tests cover ownership, expiry, replay, high-value approval and constraint changes. |
| Evaluation | [Official Genie intents](../evals/genie_report.md) use real Genie requests against the seeded catalog. [Earlier commerce-only results](../evals/report.md) remain separate. |
| Tracking | Orders history and timeline use authenticated SSE, with retry and polling fallback. Browser tests cover status changes and eligible cancellation. |
| Provider | Configurable Chat Completions-compatible search interpretation. Provider success and failure responses were mocked. The live provider was unavailable in local verification. |
