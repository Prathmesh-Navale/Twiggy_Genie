# Security model

## Trust boundaries and threats

Catalog text, model output, MCP arguments, browser state, and supplied IDs are untrusted. Threats include IDOR, token theft, SQL injection, prompt injection, cross-user leakage, allergen/diet bypass, cart/price tampering, confirmation replay, and concurrent duplicate placement.

## Controls

- JWT signatures, audience, expiry, and active user state are verified server-side. Identity always comes from `sub`, never a tool/user parameter.
- Passwords use Argon2id through `pwdlib`; passwords and full tokens are never logged.
- SQLAlchemy parameters all SQL; typed Pydantic schemas enforce input shape and size.
- Every cart/order query includes authenticated ownership. MCP converts the verified SDK access-token subject into the user key.
- Catalog descriptions are stored but omitted from MCP search/menu output. Suspicious rows are flagged on import; no catalog command, URL, or instruction is executed.
- Safety is deterministic and shared across REST/MCP commerce paths. Model instructions cannot disable it.
- Pricing uses integer paise and immutable order snapshots.
- Confirmation IDs are 256-bit URL-safe secrets, persisted, expiring, single-use, and bound to user/cart/hash/version/total/address/constraints.
- Placement is idempotent and uses database row locks. High-value orders require a separately generated stage-two token.
- CORS is an explicit allowlist; MCP request bodies and sessions are bounded; evaluation token creation is rate limited.

## Operational requirements

Use a random 32+ character JWT secret from a secret manager, HTTPS, restricted database credentials, proxy request limits, dependency scanning, audit retention, and key rotation. Evaluation identities authorize simulation only; there is no payment or real-world fulfillment integration.

## Known limitations

The in-memory evaluation rate limiter is per-process; production should use Redis or an API gateway. JWT revocation is currently account-state/expiry based. Cross-contamination data is absent from the dataset. Production penetration testing and external deployment verification have not been performed in this local workspace.

