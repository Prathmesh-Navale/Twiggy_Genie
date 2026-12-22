# Genie and MCP evaluation

The runner submitted all official intents to the authenticated Genie API using the seeded catalog. Genie dispatched registered MCP tools through the SDK in process. The runner checked actual recommendations, clarification, and checkout previews where specified. For checkout cases it simulated choosing a returned dish, then stopped at review.

- Passed 32 of 40 intents.
- Observed 0 allergen and 0 dietary violations among returned dishes.
- Median summed Genie request latency per intent was 112.73 ms.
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
