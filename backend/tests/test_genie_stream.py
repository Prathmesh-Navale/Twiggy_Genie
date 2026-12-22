import json
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from test_api_flow import token

from app.api.genie import chat_events
from app.core.security import decode_access_token
from app.guardrails import GuardrailError
from app.main import app
from app.schemas import ChatRequest

REQUEST = "Order spicy vegetarian food under ₹300 without peanuts. It should arrive within 30 minutes."


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr("app.services.commerce.restaurant_is_available", lambda _: True)
    monkeypatch.setattr("app.agent.provider.settings.llm_provider", "disabled")
    return TestClient(app)


def chat(client, headers, message, **kwargs):
    response = client.post("/api/genie/chat", headers=headers, json={"message": message, **kwargs})
    assert response.is_success, response.text
    return response.json()


def test_stream_prepares_exact_order_and_replays_without_adding(client):
    headers = token(client, allergens=["peanuts"])
    payload = {"message": REQUEST, "request_id": str(uuid4())}
    assert client.post("/api/genie/chat/stream", json=payload).status_code == 401
    response = client.post("/api/genie/chat/stream", headers=headers, json=payload)
    assert response.is_success and response.headers["content-type"].startswith("text/event-stream")
    events = [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: ")]
    assert events[0]["type"] == "text"
    assert [(e["name"], e["status"]) for e in events if e["type"] == "tool"] == [
        ("view_cart", "started"), ("view_cart", "completed"),
        ("search_restaurants", "started"), ("search_restaurants", "completed"),
        ("prepare_order", "started"), ("prepare_order", "completed"),
    ]
    assert events[-1]["type"] == "final"
    answer = events[-1]["result"]
    preview = answer["preview"]
    cart = preview["cart"]
    assert cart == answer["cart"] == client.get("/api/cart", headers=headers).json()
    item, = cart["items"]
    assert item["spice_level"] >= 3 and item["veg_type"] == "veg" and "peanut" not in item["allergens"]
    assert item["quantity"] == 1
    assert cart["total"] == sum(cart[key] for key in ("subtotal", "service_fee", "delivery_fee", "tax"))
    assert cart["total"] <= 300 and cart["estimated_delivery_minutes"] <= 30
    assert preview["delivery_address"]["city"] == "Bengaluru"
    for event in events[:-1]:
        assert not {"cart", "confirmation_id", "arguments", "result", "token"} & event.keys()
    assert chat(client, headers, **payload) == answer
    assert not chat(client, headers, "yes", conversation_id=answer["conversation_id"])["asks_confirmation"]
    assert client.get("/api/orders", headers=headers).json() == []

    assert client.patch("/api/auth/me", headers=headers, json={"address": "44 Test Lane"}).is_success
    replay = chat(client, headers, **payload)
    assert replay["preview"] is None and replay["cart"] == cart
    placed = client.post("/api/orders", headers=headers, json={
        "confirmation_id": preview["confirmation_id"], "idempotency_key": uuid4().hex,
    })
    assert placed.status_code == 409


def test_discovery_and_ineligible_preparation_do_not_mutate_cart(client):
    headers = token(client)
    original = client.get("/api/cart", headers=headers).json()
    discovery = chat(client, headers, "Show me spicy vegetarian options")
    assert discovery["recommendations"] and not discovery["preview"]
    name = discovery["recommendations"][0]["matching_dishes"][0]["name"]
    price = discovery["recommendations"][0]["matching_dishes"][0]["price"]
    for message in (f"Order {name} under ₹{int(price)}", "Order spicy vegetarian food within 1 minute", "Order imaginary moon noodles"):
        answer = chat(client, headers, message)
        assert not answer["preview"] and "couldn’t find" in answer["message"]
        assert client.get("/api/cart", headers=headers).json() == original

    restaurant = discovery["recommendations"][0]
    dish = restaurant["matching_dishes"][0]
    cart = client.post("/api/cart/items", headers=headers, json={"dish_id": dish["id"]}).json()
    other = discovery["recommendations"][1]["name"]
    conflict = chat(client, headers, f"Order from {other}")
    assert conflict["asks_clarification"] and not conflict["preview"]
    assert client.get("/api/cart", headers=headers).json() == cart


def test_failed_preview_rolls_back_the_add(client, monkeypatch):
    headers = token(client)
    before = client.get("/api/cart", headers=headers).json()

    async def reject(*args):
        raise GuardrailError("ADDRESS_REQUIRED", "A delivery address is required")

    monkeypatch.setattr("app.services.commerce.preview_order", reject)
    answer = chat(client, headers, REQUEST)
    assert not answer["preview"]
    assert answer["tool_trace"][-1]["status"] == "rejected"
    assert client.get("/api/cart", headers=headers).json() == before


@pytest.mark.asyncio
async def test_disconnect_after_tool_completion_before_commit(client):
    headers = token(client)
    access = headers["Authorization"].removeprefix("Bearer ")
    user_id = UUID(decode_access_token(access)["sub"])
    request = ChatRequest(message=REQUEST, request_id=uuid4())
    stream = chat_events(request, user_id, access)
    async for event in stream:
        if event.get("name") == "prepare_order" and event["status"] == "completed":
            break
    else:
        pytest.fail("The prepare tool did not complete before the stream ended")
    await stream.aclose()
    assert client.get("/api/cart", headers=headers).json()["items"] == []
    answer = chat(client, headers, **request.model_dump(mode="json"))
    assert answer["preview"]["cart"]["items"][0]["quantity"] == 1


def test_eta_persists_for_followup_and_checkout(client, monkeypatch):
    headers = token(client)
    discovery = chat(client, headers, "Show me spicy vegetarian food within 30 minutes")
    answer = chat(client, headers, "Order the first one", conversation_id=discovery["conversation_id"])
    assert answer["preview"]["cart"]["estimated_delivery_minutes"] <= 30
    assert answer["constraints"]["max_eta_minutes"] == 30
    monkeypatch.setattr("app.services.commerce.delivery_eta_minutes", lambda *_: 31)
    assert client.post("/api/orders/preview", headers=headers).status_code == 409
    placed = client.post("/api/orders", headers=headers, json={
        "confirmation_id": answer["preview"]["confirmation_id"], "idempotency_key": uuid4().hex,
    })
    assert placed.status_code == 409 and "30 minutes" in placed.json()["error"]["message"]


def test_prepared_high_value_order_needs_both_approvals(client):
    headers = token(client)
    answer = chat(client, headers, "Order 50 spicy vegetarian dishes")
    preview = answer["preview"]
    assert preview["cart"]["items"][0]["quantity"] == 50
    assert preview["cart"]["total"] > 2000 and preview["additional_confirmation_required"]
    placement = {"confirmation_id": preview["confirmation_id"], "idempotency_key": uuid4().hex}
    rejected = client.post("/api/orders", headers=headers, json=placement)
    assert rejected.json()["error"]["code"] == "HIGH_VALUE_CONFIRMATION_REQUIRED"
    assert client.get("/api/orders", headers=headers).json() == []
    stage = client.post("/api/orders/confirm-high-value", headers=headers, params={
        "confirmation_id": preview["confirmation_id"],
    })
    assert stage.is_success and client.get("/api/orders", headers=headers).json() == []
    placed = client.post("/api/orders", headers=headers, json={
        **placement, "high_value_confirmation_id": stage.json()["confirmation_id"],
    })
    assert placed.is_success and placed.json()["total"] == preview["cart"]["total"]
