# Twiggy Genie implementation plan

Status legend: `[x]` verified locally, `[~]` implemented but not production-verified, `[ ]` pending.

## Phase checklist

- [x] Inspect README, JSON/CSV schemas, all 40 intents, integrity, distributions, and injected records.
- [x] Create requirement traceability and dataset mapping.
- [x] Establish monorepo, pinned dependencies, settings validation, database layer, and idempotent seed.
- [x] Implement access tokens, Argon2id passwords, profiles, ownership, and exact `/api/eval/token` route.
- [x] Implement safe search, menu, cart, deterministic pricing, ETA, preview, place, track, cancel, and history.
- [x] Enforce diet, allergens, city, opening hours, budgets, immutable order snapshots, replay protection, and high-value confirmation.
- [x] Expose official MCP Streamable HTTP at `/mcp` with bearer validation and mandatory tools.
- [~] Build a responsive web commerce shell and authoritative live cart.
- [x] Implement persisted LangGraph constraint extraction, clarification, safe catalog search, and real web recommendations.
- [~] Provider-backed tool calling and conversational cart mutation require an LLM credential and further verification.
- [x] Add dataset, unit, integration, isolation, allergen, and replay tests.
- [~] Add all-40 safety evaluation runner; recorded results are generated only after an actual run.
- [x] Add Dockerfiles, Compose, migration, seed, and CI configuration.
- [ ] Verify production deployment URLs and external MCP Inspector (requires hosting credentials).
- [ ] Bonus voice and group ordering.

## Technical assumptions

- Dataset `price` is whole INR and becomes integer paise on import.
- `is_open=false` is an overriding closure; `open_hours` is evaluated in Asia/Kolkata and supports overnight ranges.
- Travel speed defaults to 20 km/h and is explicitly an estimate. If user coordinates are absent, only preparation time is shown.
- One active cart contains dishes from one restaurant.
- Tax is configured in basis points and rounded half-up to the nearest rupee; fees are configured in paise.
- Dataset allergen data describes ingredients, not cross-contamination guarantees.
- Evaluation accounts and all order operations are simulations; no payment integration exists.

## Risks and mitigations

| Risk | Mitigation |
|---|---|
| Prompt injection in catalog text | Flag on import, omit descriptions from tool results, structured fields only, code-enforced authorization and safety |
| LLM supplies malicious IDs or quantities | Typed schemas, existence/ownership checks, quantity constraints, complete revalidation |
| Preview replay or race | Random persisted ID, row locks, cart hash/version/total/address binding, single-use timestamp, idempotency key |
| Stale price or closed restaurant | Snapshot price on cart add; revalidate opening state, diet, allergens, total at preview and placement |
| Cross-user leakage | Identity exclusively derived from verified JWT subject; every user resource query includes owner predicate |
| Simulator concurrency | `FOR UPDATE SKIP LOCKED` and legal transition map |
| Provider unavailable | Commerce remains functional; provider-disabled state is reported rather than fabricated |

