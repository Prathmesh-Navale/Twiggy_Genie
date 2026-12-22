import asyncio
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import update
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool
from test_api_flow import token
from test_genie_stream import chat

from app.core.config import settings
from app.core.database import SessionLocal
from app.main import app
from app.models.groups import GroupInvite


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr("app.services.commerce.restaurant_is_available", lambda _: True)
    monkeypatch.setattr("app.agent.provider.settings.llm_provider", "disabled")
    if settings.database_url.startswith("postgresql"):
        # TestClient and the concurrent request workers use independent event loops.
        test_engine = create_async_engine(settings.database_url, poolclass=NullPool)
        monkeypatch.setitem(SessionLocal.kw, "bind", test_engine)
    return TestClient(app)


def test_hinglish_constraints_and_consent(client):
    headers = token(client)
    before = client.get("/api/cart", headers=headers).json()
    discover = chat(client, headers, "Spicy veg options dikhao")
    assert discover["recommendations"] and not discover["preview"]
    assert client.get("/api/cart", headers=headers).json() == before

    request = "300 ke andar spicy veg kuch order karo, peanuts nahi, 30 minute mein chahiye"
    answer = chat(client, headers, request)
    preview = answer["preview"]
    assert preview, answer
    cart = preview["cart"]
    item, = cart["items"]
    assert item["veg_type"] == "veg" and item["spice_level"] >= 3 and "peanut" not in item["allergens"]
    assert cart["hard_budget"] == 300 and cart["estimated_delivery_minutes"] <= 30
    assert cart["total"] <= 300 and cart["total"] > cart["subtotal"]
    assert "confirmation button" in chat(client, headers, "Haan, confirm kar do")["message"]
    assert client.get("/api/orders", headers=headers).json() == []
    for impossible in (
        "1 ke andar spicy veg kuch order karo, 30 minute mein chahiye",
        "300 ke andar spicy veg kuch order karo, 1 minute mein chahiye",
        "300 ke andar spicy veg kuch order karo, bina anjaan ingredient",
    ):
        result = chat(client, headers, impossible)
        assert not result["preview"] and result["message"]
        assert client.get("/api/cart", headers=headers).json() == cart
    assert chat(client, headers, "३०० के अंदर स्पाइसी वेज कुछ ऑर्डर करो, मूंगफली नहीं, ३० मिनट में चाहिए")["message"]


def test_hinglish_cart_references(client):
    headers = token(client)
    restaurant = client.get("/api/restaurants?limit=1", headers=headers).json()[0]
    first, second, *_ = restaurant["matching_dishes"]
    def add(dish):
        return client.post("/api/cart/items", headers=headers, json={"dish_id": dish["id"]})
    assert add(first).is_success
    assert chat(client, headers, "Isko do kar do")["cart"]["items"][0]["quantity"] == 2
    assert add(second).is_success
    result = chat(client, headers, "Isko teen kar do")
    assert result["asks_clarification"]
    assert sorted(item["quantity"] for item in result["cart"]["items"]) == [1, 2]


def test_explicit_memory_survives_login_and_can_be_cleared(client):
    credentials = {"email": f"memory-{uuid4().hex}@example.com", "password": "fixture-password"}
    signup = client.post("/api/auth/signup", json={
        **credentials, "name": "Memory Tester", "city": "Bengaluru", "diet": "jain",
        "allergens": ["peanuts"], "budget": 50, "address": "10 Local Test Road",
    })
    assert signup.is_success, signup.text
    headers = {"Authorization": f"Bearer {signup.json()['token']}"}
    other = token(client)
    ask = chat(client, headers, "Remember that I like spicy food", request_id=str(uuid4()))
    assert "saved" in ask["message"]
    result = chat(client, headers, "under ₹300 today", conversation_id=ask["conversation_id"])
    assert client.get("/api/auth/me", headers=other).json()["prefer_spicy"] is None
    assert result["message"]
    logged_in = client.post("/api/auth/login", json=credentials)
    headers = {"Authorization": f"Bearer {logged_in.json()['token']}"}
    profile = client.get("/api/auth/me", headers=headers).json()
    assert profile["prefer_spicy"] is True and profile["budget"] == 50 and profile["diet"] == "jain"
    assert profile["allergens"] == ["peanut"]
    recommendations = chat(client, headers, "Spicy veg options dikhao")["recommendations"]
    assert recommendations
    assert all(d["jain_friendly"] and "peanut" not in d["allergens"] for r in recommendations for d in r["matching_dishes"])
    clear = client.patch("/api/auth/me", headers=headers, json={"prefer_spicy": None, "allergens": [], "diet": None, "budget": None})
    assert clear.is_success, clear.text
    profile = clear.json()
    assert profile["prefer_spicy"] is None and profile["allergens"] == [] and profile["budget"] is None
    assert profile["diet"] == "nonveg" and profile["address"]["address"] == "10 Local Test Road"


def setup_group(client, monkeypatch):
    monkeypatch.setattr("app.services.groups.restaurant_is_available", lambda _: True)
    owner = token(client, budget=1)
    member = token(client)
    outsider = token(client)
    restaurant = client.get("/api/restaurants?limit=1", headers=owner).json()[0]
    group_id = uuid4()
    base = f"/api/groups/{group_id}"
    settings = {"address": "24 Test Group Lane", "city": "Bengaluru", "budget": 50000, "max_eta_minutes": 60}
    response = client.post("/api/groups", headers=owner, json={"id": str(group_id), "restaurant_id": restaurant["id"], **settings})
    assert response.is_success, response.text
    return owner, member, outsider, base, settings, response.json()


def invite_member(client, owner, member, base):
    invite = client.post(base + "/invites", headers=owner, json={}).json()
    joined = client.post(base + "/join", headers=member, json={"token": invite["token"]})
    assert joined.is_success, joined.text
    return invite, joined.json()


def edit(client, base, headers, dish, version, quantity=1, owner_id=None, request_id=None):
    return client.patch(f"{base}/items/{dish}", headers=headers, json={
        "version": version, "quantity": quantity, "owner_id": owner_id, "request_id": request_id or str(uuid4()),
    })


def test_group_authorization_concurrency_and_single_order(client, monkeypatch):
    owner, member, outsider, base, settings, group = setup_group(client, monkeypatch)
    assert client.get(base, headers=outsider).status_code == 404
    assert client.get(base + "/menu", headers=outsider).status_code == 404
    invite, joined = invite_member(client, owner, member, base)
    assert joined["address"] is None and "diet" not in str(joined["members"])
    assert client.post(base + "/preview", headers=member, json={"version": joined["version"]}).status_code == 403
    assert client.delete(base + "/invites", headers=owner).is_success
    assert client.post(base + "/join", headers=outsider, json={"token": invite["token"]}).status_code == 404
    menu = client.get(base + "/menu", headers=member).json()
    dish = next(d for d in menu if d["price"] > 50)
    version = joined["version"]
    member_id = joined["viewer_id"]
    request_id = str(uuid4())
    assert client.patch(base + "/items/" + dish["id"], headers=member, json={
        "version": version, "request_id": str(uuid4()), "owner_id": group["viewer_id"], "quantity": 1,
    }).status_code == 403
    with ThreadPoolExecutor(2) as executor:
        first = executor.submit(edit, client, base, member, dish["id"], version, 1, member_id, request_id)
        second = executor.submit(edit, client, base, owner, dish["id"], version, 2)
        responses = [first.result(), second.result()]
    assert sorted(response.status_code for response in responses) == [200, 409], [r.text for r in responses]
    updated = next(r.json() for r in responses if r.is_success)
    if responses[0].is_success:
        assert edit(client, base, member, dish["id"], version, 1, member_id, request_id).json()["version"] == updated["version"]
    else:
        updated = edit(client, base, member, dish["id"], updated["version"]).json()
    removed = edit(client, base, owner, dish["id"], updated["version"], 0, member_id)
    assert removed.is_success and removed.json()["removals"][0]["actor_id"] == group["viewer_id"]
    filled = edit(client, base, member, dish["id"], removed.json()["version"], 40)
    assert filled.is_success, filled.text
    preview = client.post(base + "/preview", headers=owner, json={"version": filled.json()["version"]}).json()
    assert preview["additional_confirmation_required"]
    assert preview["totals"]["total"] > 2000
    place = {"confirmation_id": preview["confirmation_id"], "idempotency_key": str(uuid4())}
    assert client.post(base + "/confirm", headers=owner, json=place).status_code == 409
    assert client.post(base + "/confirm", headers=member, json=place).status_code == 403
    assert client.patch("/api/auth/me", headers=member, json={"allergens": ["sesame"]}).is_success
    assert client.post(base + "/confirm", headers=owner, json=place).status_code == 409
    preview = client.post(base + "/preview", headers=owner, json={"version": filled.json()["version"]}).json()
    settings["address"] = "41 Updated Group Lane"
    new_group = client.patch(base, headers=owner, json={**settings, "version": filled.json()["version"]}).json()
    assert client.post(base + "/confirm", headers=owner, json={
        **place, "confirmation_id": preview["confirmation_id"],
    }).status_code == 409
    preview = client.post(base + "/preview", headers=owner, json={"version": new_group["version"]}).json()
    place["confirmation_id"] = preview["confirmation_id"]
    approval = client.post(base + "/approve-high-value", headers=owner, json={"confirmation_id": place["confirmation_id"]})
    place["high_value_confirmation_id"] = approval.json()["confirmation_id"]
    with ThreadPoolExecutor(2) as executor:
        placements = list(executor.map(lambda _: client.post(base + "/confirm", headers=owner, json=place), range(2)))
    assert all(response.is_success for response in placements), [r.text for r in placements]
    order = placements[0].json()
    assert placements[1].json()["id"] == order["id"]
    assert client.post(base + "/confirm", headers=owner, json={**place, "idempotency_key": str(uuid4())}).status_code == 409
    assert [o["id"] for o in client.get("/api/orders", headers=owner).json()] == [order["id"]]
    assert client.get(base + "/order", headers=member).json()["history"][0]["status"] == "PLACED"
    assert client.get(base + "/order", headers=outsider).status_code == 404
    assert client.get("/api/orders", headers=member).json() == []
    assert client.get("/api/cart", headers=member).json()["items"] == []


def test_group_restrictions_and_expired_invite(client, monkeypatch):
    owner, member, outsider, base, settings, group = setup_group(client, monkeypatch)
    invite, joined = invite_member(client, owner, member, base)

    async def expire():
        async with SessionLocal.begin() as session:
            await session.execute(
                update(GroupInvite).where(GroupInvite.group_id == UUID(group["id"]))
                .values(expires_at=datetime(2000, 1, 1, tzinfo=UTC))
            )

    asyncio.run(expire())
    assert client.post(base + "/join", headers=outsider, json={"token": invite["token"]}).status_code == 404

    dish = next(d for d in client.get(base + "/menu", headers=member).json() if d["allergens"])
    allergy = dish["allergens"][0]
    assert client.patch("/api/auth/me", headers=member, json={"allergens": [allergy]}).is_success
    denied = edit(client, base, member, dish["id"], joined["version"])
    assert denied.status_code == 409 and "owner" in denied.text and allergy not in denied.text
    allowed = edit(client, base, owner, dish["id"], joined["version"])
    assert allowed.is_success, allowed.text
    reduced = client.patch(base, headers=owner, json={
        **settings, "version": allowed.json()["version"], "budget": int(dish["price"]), "max_eta_minutes": 1,
        "exclusions": [allergy],
    }).json()
    assert len(reduced["warnings"]) == 3
    assert client.post(base + "/preview", headers=owner, json={"version": reduced["version"]}).status_code == 409
