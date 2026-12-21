# Final engineering report

## Delivered

- Normalized async SQLAlchemy model for users, profiles, addresses, catalog, allergen joins, carts, immutable order snapshots, confirmations, status history, conversations, messages, preferences, and audits.
- Verified/idempotent import of all 120 restaurants and 3,000 dishes; stable IDs preserved; three injected descriptions flagged.
- Secure auth/profile API and exact fresh-user `POST /api/eval/token` endpoint.
- Deterministic search, menu, ETA, opening-hours, cart, price, budget, preview, place, history, tracking, cancellation, simulator, and SSE status endpoint.
- Central diet/allergen guardrails and server-side active constraints.
- Cryptographically random, expiring, persisted, cart/address/total-bound, single-use confirmations with replay/idempotency protection and extra >₹2,000 stage.
- Official MCP SDK v2 Streamable HTTP server at `/mcp`, verified with the real SDK client and 14 typed tools.
- Persisted LangGraph discovery/clarification flow with English/Hinglish constraint extraction and actual catalog results.
- Responsive Next.js application with authoritative cart and safe execution trace.
- Dockerfiles, Compose, Alembic, CI, environment template, architecture, security, mapping, and traceability documentation.

## Verification evidence

- Dataset seed assertion: 120 restaurants, 3,000 dishes.
- Ruff: clean.
- Backend: 18 tests passed (diet matrix, aliases, budget/price/ETA, regular and overnight hours, dataset/FK integrity, injection fixtures, auth/isolation, allergen rejection, complete placement, replay rejection).
- Frontend: TypeScript passed; optimized Next.js production build passed.
- MCP: initialized over real HTTP, listed 14 tools, and called authenticated `view_cart` successfully.
- Official-intent safety runner: all 40 executed; 35 successes; five retained no-match/task failures (5, 15, 20, 29, 34); zero observed allergen violations; zero observed dietary violations; P50 278.77 ms. Token/cost data unavailable because the run was provider-disabled.

## Genuine failure and correction

The first 40-intent run stopped at intent 31 with HTTP 429. Root cause: evaluation-token abuse protection allowed 30 requests/minute, below the official suite size. The default was raised to 120/minute—still bounded—and the clean rerun completed all 40. Earlier integration also exposed and corrected an omitted SQLAlchemy async dependency, new-cart relationship loading, and SQLite timezone normalization.

## Endpoint summary

- REST: `/api/auth/*`, `/api/eval/token`, `/api/restaurants`, `/api/restaurants/{id}/menu`, `/api/cart*`, `/api/orders*`, `/api/genie/chat`.
- Live status: `/api/orders/{id}/events` (SSE).
- MCP: `/mcp` with bearer-token authentication.
- Operations: `/health`, `/ready`, `/docs`.

## Demonstration walkthrough

1. Obtain a new vegetarian/peanut-allergic evaluation token.
2. Ask Genie in Hinglish for spicy food within a budget; inspect real recommendations and safe trace.
3. Search/get menu through MCP; attempt an incompatible dish and observe deterministic rejection.
4. Add a valid dish, view authoritative fees/total, and call `preview_order`.
5. Show that cart mutation invalidates the preview; preview again and explicitly confirm.
6. Place with an idempotency key, replay the ID to observe rejection, and follow persisted status/SSE updates.
7. Use a second token to demonstrate cart/order isolation.

## Not claimed complete

No production deployment or public GitHub repository was created or verified. Provider-backed tool-calling cart mutation through Genie, frontend SSE consumption, inferred-preference controls, external hosted MCP Inspector, voice ordering, and group ordering remain. These are documented instead of represented as passing.
