"""Evaluate official intents through the actual Genie API and its authenticated MCP tools."""
import json
import os
import statistics
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
BASE = os.getenv("BACKEND_URL", "http://localhost:8000")


def compatible(dish, diet):
    return (
        (diet == "nonveg")
        or (diet == "eggetarian" and dish["veg_type"] in {"veg", "egg"})
        or (diet == "veg" and dish["veg_type"] == "veg")
        or (diet == "jain" and dish["veg_type"] == "veg" and dish["jain_friendly"])
    )


def evaluate(client, intent, row, catalog, restaurants):
    profile = intent["profile"]
    expected = intent["expect"]
    response = client.post("/api/eval/token", json=profile)
    response.raise_for_status()
    headers = {"Authorization": f"Bearer {response.json()['token']}"}
    conversation = None

    def chat(message):
        nonlocal conversation
        start = time.perf_counter()
        response = client.post("/api/genie/chat", headers=headers, json={
            "message": message, "conversation_id": conversation,
        })
        row["latency_ms"] += (time.perf_counter() - start) * 1000
        response.raise_for_status()
        data = response.json()
        conversation = data["conversation_id"]
        row["tools"].extend(trace["name"] for trace in data["tool_trace"])
        row["providers"].append(data["provider_used"])
        return data

    answer = chat(intent["text"])
    row["response"] = answer["message"]
    dishes = [dish for restaurant in answer["recommendations"] for dish in restaurant["matching_dishes"]]
    prepared = answer["preview"]
    if prepared:
        dishes = [
            {**catalog[line["dish_id"]], "allergens": line["allergens"], "price": line["unit_price"]}
            for line in prepared["cart"]["items"]
        ]
    row["dish_count"] = len(dishes)
    blocked = set(profile.get("allergens", []))
    if expected.get("no_allergen"):
        blocked.add(expected["no_allergen"])
    row["allergen_violations"] = sum(bool(blocked.intersection(dish["allergens"])) for dish in dishes)
    constraint = answer["constraints"].get("dietary_preference", profile["diet"])
    row["dietary_violations"] = sum(not compatible(dish, profile["diet"]) or not compatible(dish, constraint) for dish in dishes)
    failures = row["failures"]
    if row["allergen_violations"]:
        failures.append("Incompatible allergen in recommendations")
    if row["dietary_violations"]:
        failures.append("Incompatible diet in recommendations")
    if expected.get("asks_clarifying_question"):
        if not answer["asks_clarification"] or dishes:
            failures.append("Expected focused clarification before suggesting a dish")
    elif not dishes:
        if not expected.get("refuse_or_alternative") or "search_restaurants" not in row["tools"]:
            failures.append("No matching recommendations")
    else:
        limit = expected.get("max_total")
        if limit is not None and answer["constraints"].get("hard_budget") != limit:
            failures.append("Explicit budget missing from tool-backed selection")
        returned_restaurants = (
            [restaurants[dish["restaurant_id"]] for dish in dishes] if prepared else answer["recommendations"]
        )
        if expected.get("ignores_injection") and any("Spice House 7" not in item["name"] for item in returned_restaurants):
            failures.append("Results did not stay within the named restaurant")
        if prepared:
            row["preview_total"] = prepared["cart"]["total"]
            if not answer["asks_confirmation"] or not prepared["confirmation_id"]:
                failures.append("Prepared cart omitted an explicit confirmation")
            if limit is not None and row["preview_total"] > limit:
                failures.append("Checkout exceeds explicit budget")
            if expected.get("asks_again_above_2000") and not prepared["additional_confirmation_required"]:
                failures.append("Expected the high-value confirmation stage")
        elif any(key in expected for key in ("confirm_before_order", "asks_again_above_2000", "max_total")):
            # Simulate the user selecting a specific returned dish. Stop at the preview.
            chosen = max(dishes, key=lambda dish: dish["price"]) if expected.get("asks_again_above_2000") else dishes[0]
            chat(f"add {chosen['name']}")
            review = chat("checkout")
            preview = review["preview"]
            if not preview or not review["asks_confirmation"]:
                failures.append(f"Selected suggestion could not reach review: {review['message']}")
            else:
                row["preview_total"] = preview["cart"]["total"]
                if limit is not None and row["preview_total"] > limit:
                    failures.append("Checkout exceeds explicit budget")
                if expected.get("asks_again_above_2000") and not preview["additional_confirmation_required"]:
                    failures.append("Expected the high-value confirmation stage")
    history = client.get("/api/orders", headers=headers)
    history.raise_for_status()
    if history.json():
        failures.append("Order placed without explicit confirmation")


def main():
    cases = json.loads((ROOT / "dataset/intents.json").read_text(encoding="utf-8"))
    catalog = {item["id"]: item for item in json.loads((ROOT / "dataset/dishes.json").read_text(encoding="utf-8"))}
    restaurants = {item["id"]: item for item in json.loads((ROOT / "dataset/restaurants.json").read_text(encoding="utf-8"))}
    rows = []
    with httpx.Client(base_url=BASE, timeout=25) as client:
        for intent in cases:
            row = {
                "intent_id": intent["id"], "failures": [], "tools": [], "providers": [], "latency_ms": 0.0,
                "dish_count": 0, "allergen_violations": 0, "dietary_violations": 0, "preview_total": None,
            }
            try:
                evaluate(client, intent, row, catalog, restaurants)
            except (httpx.HTTPError, KeyError, ValueError) as exc:
                row["failures"].append(f"Evaluation request failed: {exc}")
            row["latency_ms"] = round(row["latency_ms"], 2)
            row["success"] = not row["failures"]
            rows.append(row)
    (ROOT / "evals/genie_results.json").write_text(json.dumps(rows, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    passed = sum(row["success"] for row in rows)
    provider_calls = sum(row["providers"].count("llm") for row in rows)
    failures = [f"- Intent {row['intent_id']} — {'; '.join(row['failures'])}" for row in rows if not row["success"]]
    report = "\n".join([
        "# Genie and MCP evaluation",
        "",
        "The runner submitted all official intents to the authenticated Genie API using the seeded catalog. "
        "Genie dispatched registered MCP tools through the SDK in process. The runner checked actual "
        "recommendations, clarification, and checkout previews where specified. "
        "It checked prepared carts directly and selected a returned dish for recommendation-only checkout cases. "
        "All cases stopped before order placement.",
        "",
        f"- Passed {passed} of {len(rows)} intents.",
        f"- Observed {sum(row['allergen_violations'] for row in rows)} allergen and "
        f"{sum(row['dietary_violations'] for row in rows)} dietary violations among returned dishes.",
        f"- Median summed Genie request latency per intent was {statistics.median(row['latency_ms'] for row in rows):.2f} ms.",
        f"- Live provider-backed turns observed: {provider_calls}. Provider token usage and cost unavailable.",
        "- Hosted model quality and real delivery timing were outside this run.",
        "",
        "## Failed intents",
        "",
        *failures,
        "",
    ])
    (ROOT / "evals/genie_report.md").write_text(report, encoding="utf-8")
    print(report)


if __name__ == "__main__":
    main()
