"""Tests for /api/agent/query error mapping and the chat agent's token cap.

On 2026-09-23..25 the kh routing canary read HTTP 500 every morning. The cause
was an OpenRouter 402 (credit exhausted) that the route flattened into a generic
500, and each chat call reserved the provider default of 131072 output tokens,
so it failed at any balance under a few dollars even for a one-line reply.

Author: Leif Naess
"""

from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic_ai.exceptions import ModelHTTPError

from aios.api.routes import agent as agent_route

API_KEY = "test-key"


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch) -> TestClient:
    app = FastAPI()
    app.include_router(agent_route.router)
    app.state.settings = SimpleNamespace(
        agent_api_key=API_KEY, agent_rate_limit_per_minute=0, anthropic_api_key=""
    )
    app.state.context_hub = None
    app.state.context_loader = None
    app.state.model_router = None
    monkeypatch.setattr(agent_route, "get_db_session_factory", lambda: object())
    return TestClient(app)


def _raise(exc: Exception):
    async def fake(*_args: object, **_kwargs: object) -> str:
        raise exc

    return fake


def _post(client: TestClient):
    return client.post("/api/agent/query", json={"message": "hi"}, headers={"X-API-Key": API_KEY})


def test_out_of_credit_is_503_and_says_so(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    exc = ModelHTTPError(status_code=402, model_name="glm", body={"code": 402})
    monkeypatch.setattr(agent_route, "handle_message", _raise(exc))

    resp = _post(client)

    assert resp.status_code == 503
    assert "credit" in resp.json()["detail"].lower()


def test_other_provider_errors_stay_500(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    exc = ModelHTTPError(status_code=500, model_name="glm", body=None)
    monkeypatch.setattr(agent_route, "handle_message", _raise(exc))

    assert _post(client).status_code == 500


def test_unexpected_errors_stay_500(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(agent_route, "handle_message", _raise(RuntimeError("boom")))

    assert _post(client).status_code == 500
