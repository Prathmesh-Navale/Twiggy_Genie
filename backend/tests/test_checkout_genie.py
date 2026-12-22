from decimal import Decimal
from math import floor
from uuid import uuid4

from fastapi.testclient import TestClient
from test_api_flow import token

from app.main import app


def post(client, headers, path, payload=None):
    response = client.post(path, headers=headers, json=payload)
    assert response.is_success, response.text
    return response.json()


def test_exact_preview_budget_and_high_value(monkeypatch):
    monkeypatch.setattr("app.services.commerce.restaurant_is_available", lambda _: True)
    monkeypatch.setattr("app.services.pricing.settings.service_fee_paise", 2025)
    client = TestClient(app)
    headers = token(client)
    restaurants = client.get("/api/restaurants?limit=20", headers=headers).json()
    dish = next(dish for r in restaurants for dish in r["matching_dishes"] if dish["price"] >= 100)
    line = {"dish_id": dish["id"], "quantity": 1}
    cart = post(client, headers, "/api/cart/items", line)
    assert Decimal(str(cart["total"])) == sum(Decimal(str(cart[key])) for key in ("subtotal", "service_fee", "delivery_fee", "tax"))
    assert cart["total"] != floor(cart["total"])
    rejected = client.post("/api/cart/items", headers=headers, json={**line, "hard_budget": floor(cart["total"])})
    assert rejected.status_code == 409 and rejected.json()["error"]["code"] == "BUDGET_EXCEEDED"
    assert client.get("/api/cart", headers=headers).json() == cart

    preview = post(client, headers, "/api/orders/preview")
    assert preview["cart"]["total"] == cart["total"]
    assert client.patch(f"/api/cart/items/{dish['id']}", headers=headers, json={"quantity": 25}).is_success
    stale = client.post("/api/orders", headers=headers, json={
        "confirmation_id": preview["confirmation_id"], "idempotency_key": uuid4().hex,
    })
    assert stale.status_code == 409
    with monkeypatch.context() as context:
        context.setattr("app.services.commerce.settings.confirmation_ttl_seconds", -1)
        expired = post(client, headers, "/api/orders/preview")
    assert client.post("/api/orders", headers=headers, json={
        "confirmation_id": expired["confirmation_id"], "idempotency_key": uuid4().hex,
    }).json()["error"]["code"] == "CONFIRMATION_EXPIRED"
    high = post(client, headers, "/api/orders/preview")
    assert high["cart"]["total"] > 2000 and high["additional_confirmation_required"]
    place = {"confirmation_id": high["confirmation_id"], "idempotency_key": uuid4().hex}
    assert client.post("/api/orders", headers=headers, json=place).json()["error"]["code"] == "HIGH_VALUE_CONFIRMATION_REQUIRED"
    stage = post(client, headers, f"/api/orders/confirm-high-value?confirmation_id={high['confirmation_id']}")
    order = post(client, headers, "/api/orders", {**place, "high_value_confirmation_id": stage["confirmation_id"]})
    assert order["total"] == high["cart"]["total"]
    assert post(client, headers, "/api/orders", place)["id"] == order["id"]


def test_genie_followups_use_mcp_and_never_place_on_yes(monkeypatch):
    monkeypatch.setattr("app.services.commerce.restaurant_is_available", lambda _: True)
    client = TestClient(app)
    headers = token(client)
    conversation = None

    def chat(message):
        nonlocal conversation
        response = post(client, headers, "/api/genie/chat", {"message": message, "conversation_id": conversation})
        conversation = response["conversation_id"]
        return response

    assert chat("make it two")["asks_clarification"]
    discovery = chat("spicy veg under 1800, no peanuts")
    assert discovery["tool_trace"][-1]["name"] == "search_restaurants"
    assert discovery["constraints"]["hard_budget"] == 1800
    dish = discovery["recommendations"][0]["matching_dishes"][0]
    assert chat(f"add {dish['name']}")["tool_trace"][0]["name"] == "add_to_cart"
    assert chat("make it two")["tool_trace"][-1]["name"] == "update_cart_item"
    assert client.get("/api/cart", headers=headers).json()["items"][0]["quantity"] == 2
    preview = chat("checkout")
    assert preview["asks_confirmation"] and preview["preview"]["cart"]["hard_budget"] == 1800
    swap = chat("swap it for something less spicy")
    assert any(entry["name"] == "swap_cart_item" and entry["status"] == "completed" for entry in swap["tool_trace"]), swap
    item = client.get("/api/cart", headers=headers).json()["items"][0]
    assert item["quantity"] == 2 and item["spice_level"] < dish["spice_level"]
    assert not chat("yes")["asks_confirmation"]
    stale = client.post("/api/orders", headers=headers, json={
        "confirmation_id": preview["preview"]["confirmation_id"], "idempotency_key": uuid4().hex,
    })
    assert stale.status_code == 409
    assert client.get("/api/orders", headers=headers).json() == []
    assert chat("track my latest order")["show_orders"]
    assert chat("remove that")["tool_trace"][-1]["name"] == "remove_from_cart"
    assert client.get("/api/cart", headers=headers).json()["items"] == []
    assert client.post("/api/genie/chat", headers=token(client), json={
        "conversation_id": conversation, "message": "track my order",
    }).status_code == 404


def test_profile_city_change_invalidates_checkout(monkeypatch):
    monkeypatch.setattr("app.services.commerce.restaurant_is_available", lambda _: True)
    client = TestClient(app)
    headers = token(client)
    dish = client.get("/api/restaurants?limit=1", headers=headers).json()[0]["matching_dishes"][0]
    post(client, headers, "/api/cart/items", {"dish_id": dish["id"]})
    preview = post(client, headers, "/api/orders/preview")
    profile = client.patch("/api/auth/me", headers=headers, json={"city": "Pune", "address": "1 Test Lane"})
    assert profile.is_success and profile.json()["address"]["address"] == "1 Test Lane"
    assert client.post("/api/orders", headers=headers, json={
        "confirmation_id": preview["confirmation_id"], "idempotency_key": uuid4().hex,
    }).status_code == 409
    cart = client.get("/api/cart", headers=headers).json()
    assert cart["validation_status"] == "invalid"
    assert client.post("/api/orders/preview", headers=headers).status_code == 409


def test_new_chat_allergen_constraint_blocks_existing_cart(monkeypatch):
    monkeypatch.setattr("app.services.commerce.restaurant_is_available", lambda _: True)
    client = TestClient(app)
    headers = token(client)
    restaurants = client.get("/api/restaurants?limit=50", headers=headers).json()
    dish = next(dish for restaurant in restaurants for dish in restaurant["matching_dishes"] if "peanut" in dish["allergens"])
    post(client, headers, "/api/cart/items", {"dish_id": dish["id"]})
    preview = post(client, headers, "/api/orders/preview")
    answer = post(client, headers, "/api/genie/chat", {"message": "No peanuts"})
    assert answer["tool_trace"][0]["name"] == "update_order_preferences"
    cart = client.get("/api/cart", headers=headers).json()
    assert cart["validation_status"] == "invalid"
    assert client.post("/api/orders", headers=headers, json={
        "confirmation_id": preview["confirmation_id"], "idempotency_key": uuid4().hex,
    }).status_code == 409
    assert client.post("/api/orders/preview", headers=headers).status_code == 409
