# Twiggy Genie

Twiggy Genie is an AI-native, database-backed food ordering platform with deterministic safety and order confirmation. It exposes a consumer web app, REST commerce API, and a genuine authenticated MCP Streamable HTTP endpoint using the official Python SDK.

## What works

- Stable import of 120 restaurants and 3,000 dishes with source IDs preserved.
- Signup/login/profile and exact `POST /api/eval/token` contract.
- Diet/allergen/city/opening-hour/price/ETA filtered discovery.
- Isolated carts, integer-paise pricing, budgets, previews, placement, tracking, history, and cancellation.
- Single-use cart-bound confirmation plus a second >₹2,000 stage.
- Fourteen typed MCP tools, including all eight mandatory names.
- Persistent order history and restart-safe status simulator.
- Responsive Next.js web app, persisted LangGraph search/clarification, safe tool trace, and authoritative cart.
- Unit, integration, isolation, injection-fixture, and replay tests.

See [IMPLEMENTATION_PLAN.md](IMPLEMENTATION_PLAN.md) for verified status and honest pending items.

## Local start

1. Copy `.env.example` to `.env` and replace `JWT_SECRET`.
2. Run `docker compose up --build`.
3. Open `http://localhost:3000`; REST docs are at `http://localhost:8000/docs`; MCP is `http://localhost:8000/mcp`.

Without Docker:

```powershell
python -m pip install -e "backend[dev]"
$env:PYTHONPATH="backend"
python backend/scripts/seed.py
uvicorn app.main:app --app-dir backend --reload
```

In another terminal:

```powershell
Set-Location frontend
npm install
npm run dev
```

## Evaluation token

```bash
curl -X POST http://localhost:8000/api/eval/token \
  -H "Content-Type: application/json" \
  -d '{"diet":"veg","allergens":["peanuts"],"city":"Pune","budget":500}'
```

Each call creates a fresh isolated simulation user. Use the returned token as `Authorization: Bearer TOKEN` for REST or MCP.

## MCP clients

MCP Inspector:

```bash
npx @modelcontextprotocol/inspector
```

Select Streamable HTTP, URL `http://localhost:8000/mcp`, and add the bearer header. A generic remote client entry is:

```json
{
  "mcpServers": {
    "twiggy": {
      "type": "http",
      "url": "http://localhost:8000/mcp",
      "headers": {"Authorization": "Bearer REPLACE_TOKEN"}
    }
  }
}
```

Tools: `search_restaurants`, `get_menu`, `add_to_cart`, `view_cart`, `preview_order`, `place_order`, `track_order`, `cancel_order`, `update_cart_item`, `remove_from_cart`, `clear_cart`, `get_order_history`, `update_order_preferences`, and `confirm_high_value_order`. A confirmation ID establishes integrity, not human consent; clients must obtain explicit consent before `place_order`.

## Quality commands

```powershell
$env:PYTHONPATH="backend"
ruff check backend
pytest backend/tests -q
Set-Location frontend
npm run typecheck
npm run build
```

Run all official safety-oriented intents against the real API:

```powershell
$env:BACKEND_URL="http://localhost:8000"
python evals/run_evals.py
```

The runner writes `evals/results.json`, `results.csv`, and `report.md`. Token usage/cost is explicitly unavailable when no model provider is configured. No evaluation results are claimed in this README until the runner has actually completed.

Latest local deterministic safety run (40/40 executed): 35 successes, five no-match/task failures, zero observed allergen violations, zero observed dietary violations, and 278.77 ms P50 latency. This is a provider-disabled commerce evaluation, not a claim that the unfinished provider-backed Genie passed full conversational end-to-end evaluation.

## Deployment

Deploy `frontend/` to Vercel with `NEXT_PUBLIC_BACKEND_URL`. Deploy the backend container to an HTTPS host that supports streaming responses and long-lived connections. Point `DATABASE_URL` at Neon/Supabase PostgreSQL, run `alembic upgrade head` and `python scripts/seed.py`, then set the exact frontend/backend/MCP origins and secrets. Verify `/health`, `/ready`, an authenticated MCP list/call, SSE proxy behavior, and a complete simulated confirmation flow before advertising deployment.

## Judge-ready answers

1. Confirmation is backend-enforced because an LLM/client cannot be trusted to preserve cart identity, price, consent stage, or replay state.
2. The agent should ask only when a missing fact changes valid results; profile/conversation facts are reused and hard constraints are never silently relaxed.
3. Allergies and diet use a centralized compatibility service at add, preview, and placement—not model prose.
4. Catalog text is untrusted, excluded from instruction context, and cannot alter the allowlisted tool surface or server rules.
5. The MCP SDK verifies the bearer token; all resource ownership comes from its verified subject.
6. Every cart edit increments the version and invalidates prior confirmations; remaining server-side constraints stay attached to the cart.
7. Local integration found missing async dependency, relationship-loading, and timezone defects. The first all-40 evaluation then failed at intent 31 because the evaluation limiter allowed only 30 tokens/minute; it was raised to 120 without removing abuse protection, then rerun.
8. Stateless API/MCP replicas, managed PostgreSQL/connection pooling, durable queue workers, partitioning, caching, and regional catalog indexes provide the scaling path.

## Known limitations

Provider-backed Genie cart mutation/confirmation, SSE tracking UI consumption, external hosted MCP Inspector verification, inferred-preference management, voice, and group orders are not claimed complete. Deterministic LangGraph discovery and clarification are functional. No production URL or public GitHub URL exists from this local-only run.


