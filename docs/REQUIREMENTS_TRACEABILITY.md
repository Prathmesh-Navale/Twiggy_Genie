# Requirements traceability

| Requirement | Implementation | Verification |
|---|---|---|
| M1 auth/profile/eval token | `app/api/auth.py`, JWT subject identity, Argon2id | API integration tests |
| M2 commerce | `app/services/commerce.py`, `app/api/commerce.py` | end-to-end API smoke and tests |
| M3 MCP | `app/mcp/server.py`, official SDK v2 Streamable HTTP | authenticated MCP client smoke command |
| M4 agent | persisted LangGraph constraint/clarification/search flow and web recommendations | provider-backed mutation flow remains pending |
| M5 guardrails | centralized `GuardrailService`, availability, pricing, confirmation | unit/adversarial integration tests |
| M6 evaluations | `evals/run_evals.py`, all 40 intents, actual HTTP calls | results generated only by runner |
| G1 tool trace | safe readable UI trace | frontend type/build checks |
| G2 preference memory | normalized tables/profile field | inference UI pending |
| G3 live tracking | persisted history/simulator | SSE delivery UI pending |

