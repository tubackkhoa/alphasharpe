"""Users' plans on the dashboard: read from and changed through the
deployment's account service, behind the operator's session alone."""

from __future__ import annotations

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

CREDS = ("ops", "correct horse battery staple")
USER = "6f1d0c8e-3d1b-4a51-9a3e-1f2b3c4d5e6f"
SERVICE = "http://accounts.test/accounts"


@pytest.fixture
def sent(monkeypatch):
    """The account service as the dashboard reaches it, recording each call."""
    from src.packs.admin import auth, plans, routes

    calls: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        if request.method == "GET":
            return httpx.Response(
                200,
                json={
                    "default": "free",
                    "plans": [{"id": "free"}, {"id": "retail"}],
                    "assignments": {USER: {"plan": "retail"}},
                },
            )
        if b'"gold"' in request.content:
            return httpx.Response(400, json={"detail": "No such plan: gold"})
        return httpx.Response(
            200, json={"user_id": USER, "plan": "retail", "notified": True}
        )

    real = httpx.AsyncClient
    monkeypatch.setattr(
        plans.httpx,
        "AsyncClient",
        lambda **kw: real(transport=httpx.MockTransport(handler), **kw),
    )
    monkeypatch.setenv("PLATFORM_SERVICE_URL", SERVICE)
    monkeypatch.setenv("INTERNAL_SERVICE_TOKEN", "svc")
    monkeypatch.setenv("ADMIN_USERNAME", CREDS[0])
    monkeypatch.setenv("ADMIN_PASSWORD", CREDS[1])

    async def no_lock(_client):
        return False

    async def nothing(_client):
        return None

    monkeypatch.setattr(auth, "locked", no_lock)
    monkeypatch.setattr(auth, "note_failure", nothing)
    monkeypatch.setattr(auth, "clear_failures", nothing)
    app = FastAPI()
    app.include_router(routes.router)
    client = TestClient(app, base_url="http://localhost")
    return client, calls


def _login(client):
    assert (
        client.post(
            "/admin/login", json={"username": CREDS[0], "password": CREDS[1]}
        ).status_code
        == 200
    )


def test_plans_need_the_operators_session(sent):
    client, calls = sent
    assert client.get("/admin/api/plans").status_code == 401
    assert (
        client.post(
            f"/admin/api/users/{USER}/plan", json={"plan": "retail"}
        ).status_code
        == 401
    )
    assert calls == []


def test_the_plans_come_from_the_account_service(sent):
    client, calls = sent
    _login(client)
    data = client.get("/admin/api/plans").json()
    assert data["available"] is True
    assert data["assignments"][USER]["plan"] == "retail"
    (request,) = calls
    assert str(request.url) == f"{SERVICE}/api/auth/plans"
    assert request.headers["X-Service-Token"] == "svc"


def test_a_change_is_sent_with_who_made_it(sent):
    client, calls = sent
    _login(client)
    resp = client.post(f"/admin/api/users/{USER}/plan", json={"plan": "retail"})
    assert resp.status_code == 200 and resp.json()["notified"] is True
    (request,) = calls
    assert request.method == "PUT"
    assert str(request.url) == f"{SERVICE}/api/auth/plans/users/{USER}"
    assert request.read() == b'{"plan":"retail","by":"admin:ops"}'


def test_a_refused_change_says_why_and_a_bad_id_is_not_sent(sent):
    client, calls = sent
    _login(client)
    refused = client.post(f"/admin/api/users/{USER}/plan", json={"plan": "gold"})
    assert (refused.status_code, refused.json()["detail"]) == (
        400,
        "No such plan: gold",
    )
    assert (
        client.post(
            "/admin/api/users/not-a-uuid/plan", json={"plan": "retail"}
        ).status_code
        == 404
    )
    assert (
        client.post(f"/admin/api/users/{USER}/plan", content="plan=retail").status_code
        == 415
    )
    assert len(calls) == 1


def test_no_account_service_shows_no_plans(sent, monkeypatch):
    client, _ = sent
    monkeypatch.delenv("PLATFORM_SERVICE_URL")
    _login(client)
    assert client.get("/admin/api/plans").json()["available"] is False
    assert (
        client.post(
            f"/admin/api/users/{USER}/plan", json={"plan": "retail"}
        ).status_code
        == 502
    )
