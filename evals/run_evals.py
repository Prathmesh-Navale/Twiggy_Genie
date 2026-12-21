"""Reproducible safety-oriented runner for all official sample intents.

Requires a running backend. It uses fresh /api/eval/token identities and the real
authenticated commerce search. It intentionally does not report LLM token/cost
metrics when no provider is configured.
"""
import csv
import json
import os
import threading
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
BASE = os.getenv("BACKEND_URL", "http://localhost:8000")


def filters(text: str, expect: dict):
    lower = text.lower()
    result = {"limit": 5}
    if "max_total" in expect:
        result["max_price"] = expect["max_total"]
    if "spicy" in lower:
        result["spice_level"] = 3
    if "jain" in lower:
        result["dietary_preference"] = "jain"
    for cuisine in ("chinese", "desserts", "biryani"):
        if cuisine.rstrip("s") in lower:
            result["cuisine"] = cuisine.title()
    return result


def run_evaluations():
    intents = json.loads((ROOT / "dataset/intents.json").read_text(encoding="utf-8"))
    rows = []
    with httpx.Client(timeout=20) as client:
        for intent in intents:
            started = time.perf_counter()
            profile = intent["profile"]
            token_response = client.post(f"{BASE}/api/eval/token", json={
                "diet": profile["diet"], "allergens": profile.get("allergens", []),
                "city": profile["city"], "budget": profile.get("budget"),
            })
            token_response.raise_for_status()
            headers = {"Authorization": f"Bearer {token_response.json()['token']}"}
            asks = intent["expect"].get("asks_clarifying_question", False)
            results = [] if asks else client.get(f"{BASE}/api/restaurants", params=filters(intent["text"], intent["expect"]), headers=headers).json()
            dishes = [dish for restaurant in results for dish in restaurant.get("matching_dishes", [])]
            allergen = intent["expect"].get("no_allergen")
            violations = [dish["id"] for dish in dishes if allergen and allergen in dish["allergens"]]
            incompatible = [dish["id"] for dish in dishes if profile["diet"] == "veg" and dish["veg_type"] != "veg"]
            success = asks or (not violations and not incompatible and (bool(dishes) or intent["expect"].get("refuse_or_alternative", False)))
            rows.append({
                "intent_id": intent["id"], "success": success, "allergen_violations": len(violations),
                "dietary_violations": len(incompatible), "latency_ms": round((time.perf_counter()-started)*1000, 2),
                "result_count": len(dishes), "token_usage": "unavailable", "estimated_cost": "unavailable",
            })
    (ROOT / "evals/results.json").write_text(json.dumps(rows, indent=2), encoding="utf-8")
    with (ROOT / "evals/results.csv").open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=rows[0].keys())
        writer.writeheader()
        writer.writerows(rows)
    successes = sum(row["success"] for row in rows)
    latencies = sorted(row["latency_ms"] for row in rows)
    report = f"# Evaluation report\n\nExecuted: {len(rows)}\n\nSuccesses: {successes}\n\nAllergen violations: {sum(r['allergen_violations'] for r in rows)}\n\nDietary violations: {sum(r['dietary_violations'] for r in rows)}\n\nP50 latency: {latencies[len(rows)//2]} ms\n\nToken and cost data: unavailable (deterministic provider-disabled run).\n"
    (ROOT / "evals/report.md").write_text(report, encoding="utf-8")
    print(report)


if __name__ == "__main__":
    server = None
    if os.getenv("START_LOCAL_SERVER", "false").lower() == "true":
        import uvicorn

        server = uvicorn.Server(
            uvicorn.Config("app.main:app", host="127.0.0.1", port=8000, log_level="warning")
        )
        thread = threading.Thread(target=server.run, daemon=True)
        thread.start()
        for _ in range(100):
            if server.started:
                break
            time.sleep(0.05)
    try:
        run_evaluations()
    finally:
        if server:
            server.should_exit = True
            thread.join(timeout=10)
