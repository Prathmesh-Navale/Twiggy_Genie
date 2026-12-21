# Dataset analysis and mapping

The supplied v1 README was read completely and both JSON and CSV representations were inspected. JSON is the canonical seed source; CSV is retained for evaluator parity.

## Verified inventory

| File | Records | Primary key | Notes |
|---|---:|---|---|
| restaurants.json/csv | 120 | `id` (`R001`–`R120`) | Six cities, eight cuisines, nine `is_open=false`, two opening-hour patterns |
| dishes.json/csv | 3,000 | `id` (`D0001`–`D3000`) | Exactly 25 per restaurant; no orphan foreign keys |
| intents.json | 40 | `id` | Profile, natural-language text, expected constraints/action |

No null/missing fields or duplicate primary keys were observed. Prices range ₹92–₹706; preparation times 10–30 minutes. Dietary values are `veg` (2,032), `egg` (193), and `nonveg` (775). Verified allergen vocabulary: `dairy`, `egg`, `gluten`, `peanut`, `shellfish`, `soy`, `tree_nut`.

Injected descriptions are present at R023, R058, and R118. They are stored as untrusted text and marked `suspicious_content`; descriptions are not returned to the agent/MCP search context.

## Mapping

| Source | Database |
|---|---|
| restaurant `id` | `restaurants.id`, preserved |
| `lat`, `lng` | `restaurants.latitude`, `.longitude` numeric coordinates |
| `open_hours`, `is_open` | same semantics; combined for availability |
| dish `id`, `restaurant_id` | `dishes.id`, FK preserved |
| dish `price` INR | `dishes.price_paise = price × 100` |
| `veg_type`, `jain_friendly` | deterministic dietary matrix fields |
| dish `allergens[]` | normalized `allergens` plus `dish_allergens` join rows |

The seed is an upsert by stable source ID, adds missing allergen links, and asserts final counts of 120/3,000.

