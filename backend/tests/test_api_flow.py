import json
from pathlib import Path

from fastapi.testclient import TestClient

from app.main import app

DATASET = Path(__file__).resolve().parents[2] / "dataset"


def token(client: TestClient, diet="veg", allergens=None, city="Bengaluru", budget=2000):
    response = client.post("/api/eval/token", json={"diet": diet, "allergens": allergens or [], "city": city, "budget": budget})
    assert response.status_code == 200
    return {"Authorization": f"Bearer {response.json()['token']}"}


def test_evaluation_token_isolated_and_confirmation_replay(monkeypatch):
    monkeypatch.setattr("app.services.commerce.restaurant_is_available", lambda _: True)
    client = TestClient(app)
    headers = token(client)
    other_headers = token(client)
    search = client.get("/api/restaurants?max_price=500&limit=1", headers=headers)
    assert search.status_code == 200 and search.json()
    dish_id = search.json()[0]["matching_dishes"][0]["id"]
    cart = client.post("/api/cart/items", headers=headers, json={"dish_id": dish_id, "quantity": 1, "hard_budget": 2000})
    assert cart.status_code == 200
    assert cart.json()["items"][0]["dish_id"] == dish_id
    assert client.get("/api/cart", headers=other_headers).json()["items"] == []
    preview = client.post("/api/orders/preview", headers=headers)
    assert preview.status_code == 200
    confirmation = preview.json()["confirmation_id"]
    placed = client.post("/api/orders", headers=headers, json={"confirmation_id": confirmation, "idempotency_key": "pytest-order-001"})
    assert placed.status_code == 200
    replay = client.post("/api/orders", headers=headers, json={"confirmation_id": confirmation, "idempotency_key": "pytest-order-002"})
    assert replay.status_code == 409
    assert replay.json()["error"]["code"] == "CONFIRMATION_REPLAY"


def test_allergen_cart_mutation_is_rejected(monkeypatch):
    monkeypatch.setattr("app.services.commerce.restaurant_is_available", lambda _: True)
    restaurants = {r["id"]: r for r in json.loads((DATASET / "restaurants.json").read_text())}
    dishes = json.loads((DATASET / "dishes.json").read_text())
    source = next(d for d in dishes if d["veg_type"] == "veg" and "peanut" in d["allergens"] and restaurants[d["restaurant_id"]]["city"] == "Bengaluru")
    client = TestClient(app)
    response = client.post("/api/cart/items", headers=token(client, allergens=["peanuts"]), json={"dish_id": source["id"], "quantity": 1})
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "ALLERGEN_CONFLICT"

