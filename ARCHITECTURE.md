# Architecture

## System view

```mermaid
flowchart LR
  Web[Next.js web app] --> REST[FastAPI REST]
  Web --> Genie[Genie orchestration]
  External[Claude / Cursor / Inspector] -->|Bearer + Streamable HTTP| MCP[MCP /mcp]
  Genie --> MCP
  REST --> Commerce[Commerce services]
  MCP --> Commerce
  Commerce --> Guardrails[Deterministic guardrails]
  Commerce --> DB[(PostgreSQL)]
  Simulator[Order simulator] --> DB
  DB --> SSE[Status event stream]
```

FastAPI and the official MCP server share one deployment initially, but their protocol boundaries and modules are separate. The LLM is never authoritative for identity, safety, price, availability, or placement.

## Database ER diagram

```mermaid
erDiagram
  USERS ||--|| USER_PROFILES : has
  USERS ||--o{ USER_ADDRESSES : owns
  USER_PROFILES ||--o{ USER_ALLERGENS : blocks
  ALLERGENS ||--o{ USER_ALLERGENS : identifies
  RESTAURANTS ||--o{ DISHES : offers
  DISHES ||--o{ DISH_ALLERGENS : contains
  ALLERGENS ||--o{ DISH_ALLERGENS : identifies
  USERS ||--o{ CARTS : owns
  CARTS ||--o{ CART_ITEMS : contains
  DISHES ||--o{ CART_ITEMS : references
  CARTS ||--o{ ORDER_CONFIRMATIONS : binds
  USERS ||--o{ ORDERS : places
  ORDERS ||--o{ ORDER_ITEMS : snapshots
  ORDERS ||--o{ ORDER_STATUS_HISTORY : records
  USERS ||--o{ CONVERSATIONS : owns
  CONVERSATIONS ||--o{ MESSAGES : contains
  USERS ||--o{ USER_PREFERENCES : owns
  USERS ||--o{ AUDIT_LOGS : produces
```

## Request and confirmation lifecycle

```mermaid
sequenceDiagram
  participant U as User/client
  participant M as MCP
  participant C as Commerce
  participant D as PostgreSQL
  U->>M: preview_order
  M->>C: revalidate authenticated cart
  C->>D: persist random ID + cart hash/version/total/address/expiry
  C-->>U: exact preview and confirmation ID
  Note over U: Client obtains explicit human consent
  U->>M: place_order(ID, idempotency key)
  M->>C: validate again
  C->>D: lock confirmation + cart
  D-->>C: unused, unexpired, same user/state
  C->>D: atomically snapshot order + consume ID
```

Above ₹2,000, the server requires a separate stage-two confirmation bound to the same hash. Any cart/profile/address mutation deletes unused confirmations.

## Dietary matrix

| Profile | Allowed dataset semantics |
|---|---|
| veg | `veg` only |
| jain | `veg` and `jain_friendly=true` only |
| eggetarian | `veg` or `egg` |
| nonveg | `veg`, `egg`, or `nonveg` |

Allergen aliases normalize to dataset vocabulary and conflicts reject before mutation, preview, and placement. Unknown cross-contamination is never represented as guaranteed safe.

## Order state machine

`PLACED → ACCEPTED → PREPARING → OUT_FOR_DELIVERY → DELIVERED`. Cancellation is allowed only from PLACED or ACCEPTED. The simulator uses row locks with skip-locked semantics, persists every change, and naturally resumes from database state.

## Scaling strategy

Run stateless REST/MCP replicas behind an SSE-capable load balancer; use managed PostgreSQL with read replicas, PgBouncer, geospatial indexing, and partitioned audit/status tables. Move simulator work to a durable queue with idempotent consumers and PostgreSQL advisory/row locks. Cache public catalog queries without caching user safety decisions. Store conversation checkpoints separately and apply tenant-aware rate limits.

