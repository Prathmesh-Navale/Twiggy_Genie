import json

import httpx
import pytest
from fastapi.testclient import TestClient
from test_api_flow import token

from app.agent import provider
from app.main import app


@pytest.mark.parametrize("available", [True, False])
def test_search_provider_and_deterministic_fallback(monkeypatch, available):
    monkeypatch.setattr("app.services.commerce.restaurant_is_available", lambda _: True)
    monkeypatch.setattr(provider.settings, "llm_provider", "openai-compatible")
    monkeypatch.setattr(provider.settings, "llm_api_key", "test-only")
    monkeypatch.setattr(provider.settings, "llm_model", "test-model")
    requests = []

    def respond(request):
        requests.append(request)
        if not available:
            return httpx.Response(503)
        return httpx.Response(200, json={
            "choices": [{"message": {"content": json.dumps({"text": "Idli Sambar"})}}],
        })

    client_factory = httpx.AsyncClient
    monkeypatch.setattr(provider.httpx, "AsyncClient", lambda **options: client_factory(
        transport=httpx.MockTransport(respond), **options,
    ))
    client = TestClient(app)
    headers = token(client)
    response = client.post("/api/genie/chat", headers=headers, json={"message": "Find an idli for lunch"})
    assert response.status_code == 200, response.text
    data = response.json()
    assert len(requests) == 1 and requests[0].url.path.endswith("/chat/completions")
    assert data["provider_used"] == ("llm" if available else "deterministic")
    assert data["tool_trace"][-1]["name"] == "search_restaurants"
    assert data["recommendations"]
    if available:
        assert all("Idli Sambar" in dish["name"] for restaurant in data["recommendations"] for dish in restaurant["matching_dishes"])
