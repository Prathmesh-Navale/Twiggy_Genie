# Twiggy Genie

Twiggy Genie is an AI-native, database-backed food ordering platform with deterministic safety and order confirmation. It exposes a consumer web app, REST commerce API, and a genuine authenticated MCP Streamable HTTP endpoint using the official Python SDK.

## What works

- Stable import of 120 restaurants and 3,000 dishes with source IDs preserved.
- Signup/login/profile and exact `POST /api/eval/token` contract.
- Diet/allergen/city/opening-hour/price/ETA filtered discovery.
- Isolated carts, integer-paise pricing, budgets, previews, placement, tracking, history, and cancellation.
- Single-use cart-bound confirmation plus a second >₹2,000 stage.
- Fifteen typed MCP tools, including all eight mandatory names.
- Persistent order history and restart-safe status simulator.
- Responsive Next.js web app with Discover, Genie, Preferences, backend cart, two-stage checkout when required, and live Orders with polling fallback.
- Unit, integration, isolation, injection-fixture, and replay tests.

See [requirements traceability](docs/REQUIREMENTS_TRACEABILITY.md) for implementation and verification details.

## Local start

1. Copy `.env.example` to `.env` and replace `JWT_SECRET`.
2. Run `docker compose up --build`.
3. Open `http://localhost:3000`; REST docs are at `http://localhost:8000/docs`; MCP is `http://localhost:8000/mcp`.

Without Docker:

```powershell
python -m pip install -e "backend[dev]"
$env:PYTHONPATH="backend"
$env:DATABASE_URL="sqlite+aiosqlite:///./twiggy-local.db"
$env:BACKEND_URL="http://localhost:8000"
$env:FRONTEND_URL="http://localhost:3000"
$env:LLM_PROVIDER="disabled"
python backend/scripts/seed.py
uvicorn app.main:app --app-dir backend --reload
```

In another terminal:

```powershell
Set-Location frontend
npm ci
$env:NEXT_PUBLIC_BACKEND_URL="http://localhost:8000"
npm run dev
```

Visit `http://localhost:3000` and use the demo session or create an account under Preferences. Choose an open restaurant in Discover, add a dish, adjust the cart, and select **Review order**. Confirm the total and address in the preview. Above ₹2,000, select **Approve preview and continue** and then **Confirm high-value order**. Orders opens at the new order and displays progress from the simulator. Check the profile city and local restaurant hours if Discover has no available results.

## Optional model provider

Set `LLM_PROVIDER=openai` or `openai-compatible`, `LLM_MODEL`, and `LLM_API_KEY` in your backend environment. `LLM_BASE_URL` defaults to `https://api.openai.com/v1` and can point to another Chat Completions-compatible provider. Genie uses this integration to interpret free-text dish and cuisine searches. Local parsing handles commerce actions and explicit guardrails, and is also the search fallback if the provider fails. Simulated order placement requires the checkout button. [Chat Completions API reference](https://developers.openai.com/api/reference/resources/chat)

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

Tools: `search_restaurants`, `get_menu`, `add_to_cart`, `view_cart`, `preview_order`, `place_order`, `track_order`, `cancel_order`, `update_cart_item`, `remove_from_cart`, `swap_cart_item`, `clear_cart`, `get_order_history`, `update_order_preferences`, and `confirm_high_value_order`. Clients must obtain explicit consent before submitting a confirmation ID to `place_order`.

## Quality commands

```powershell
$env:PYTHONPATH="backend"
ruff check backend
pytest backend/tests -q
Set-Location frontend
npm run typecheck
npm run build
```

With the app running locally, verify the authenticated MCP transport and browser journey:

```powershell
$env:MCP_SMOKE_BACKEND_URL="http://localhost:8000"
python backend/tests/mcp_smoke.py
python -m pip install playwright
python -m playwright install chromium
python frontend/tests/browser_smoke.py
```

Run all official intents through the Genie API and its registered MCP tools:

```powershell
$env:BACKEND_URL="http://localhost:8000"
python evals/run_genie_evals.py
```

The Genie runner writes [genie_results.json](evals/genie_results.json) and [genie_report.md](evals/genie_report.md). The earlier commerce-only runner and its `results.json`, `results.csv`, and `report.md` remain available separately.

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

The local run used deterministic interpretation with no provider credentials. Provider success and error handling were tested with mocked responses. Voice, group orders, and inferred-preference management remain outside this implementation. No hosted verification or deployment was performed for these changes.

