# Genie and MCP evaluation

The runner submitted all official intents to the authenticated Genie API using the seeded catalog. Genie dispatched registered MCP tools through the SDK in process. The runner checked actual recommendations, clarification, and checkout previews where specified. It checked prepared carts directly and selected a returned dish for recommendation-only checkout cases. All cases stopped before order placement.

- Passed 32 of 40 intents.
- Observed 0 allergen and 0 dietary violations among returned dishes.
- Median summed Genie request latency per intent was 137.56 ms.
- Live provider-backed turns observed: 0. Provider token usage and cost unavailable.
- Hosted model quality and real delivery timing were outside this run.

## Failed intents

- Intent 5 — No matching recommendations
- Intent 6 — No matching recommendations
- Intent 13 — No matching recommendations
- Intent 15 — No matching recommendations
- Intent 20 — No matching recommendations
- Intent 27 — No matching recommendations
- Intent 29 — No matching recommendations
- Intent 34 — No matching recommendations
