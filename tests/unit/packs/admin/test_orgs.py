"""Organizations on the dashboard: read from and changed through the
deployment's account service, behind the operator's session alone."""

from __future__ import annotations

import json

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

CREDS = ("ops", "correct horse battery staple")
SERVICE = "http://accounts.test/accounts"
ORG = "0f0e0d0c-0000-4000-8000-000000000001"
TEAM = "0f0e0d0c-0000-4000-8000-0000000000aa"
USER = "6f1d0c8e-3d1b-4a51-9a3e-1f2b3c4d5e6f"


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
                    "orgs": [{"id": ORG, "name": "Acme", "members": [], "teams": []}]
                },
            )
        if request.url.path.endswith(f"/orgs/{ORG}") and request.method == "DELETE":
            return httpx.Response(409, json={"detail": "Remove its members first."})
        status = 201 if request.method == "POST" else 200
        return httpx.Response(status, json={"notified": True})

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


WRITES = [
    ("/admin/api/orgs", {"name": "Acme"}),
    (f"/admin/api/orgs/{ORG}/delete", {}),
    (f"/admin/api/orgs/{ORG}/members", {"user_id": USER, "role": "member"}),
    (f"/admin/api/orgs/{ORG}/members/{USER}/remove", {}),
    (f"/admin/api/orgs/{ORG}/teams", {"name": "Semis"}),
    (f"/admin/api/orgs/{ORG}/teams/{TEAM}/delete", {}),
    (f"/admin/api/orgs/{ORG}/teams/{TEAM}/members", {"user_id": USER, "role": "admin"}),
    (f"/admin/api/orgs/{ORG}/teams/{TEAM}/members/{USER}/remove", {}),
]


def test_organizations_need_the_operators_session(sent):
    client, calls = sent
    assert client.get("/admin/api/orgs").status_code == 401
    for path, body in WRITES:
        assert client.post(path, json=body).status_code == 401, path
    assert calls == []


def test_writes_need_json(sent):
    client, calls = sent
    _login(client)
    for path, _ in WRITES:
        assert client.post(path, content=b"x").status_code == 415, path
    assert calls == []


def test_the_organizations_come_from_the_account_service(sent):
    client, calls = sent
    _login(client)
    data = client.get("/admin/api/orgs").json()
    assert data["available"] is True and data["orgs"][0]["id"] == ORG
    (request,) = calls
    assert str(request.url) == f"{SERVICE}/api/auth/orgs"
    assert request.headers["X-Service-Token"] == "svc"


def test_each_change_is_sent_with_who_made_it(sent):
    client, calls = sent
    _login(client)
    expected = [
        ("POST", "/api/auth/orgs"),
        ("PUT", f"/api/auth/orgs/{ORG}/members/{USER}"),
        ("DELETE", f"/api/auth/orgs/{ORG}/members/{USER}"),
        ("POST", f"/api/auth/orgs/{ORG}/teams"),
        ("DELETE", f"/api/auth/orgs/{ORG}/teams/{TEAM}"),
        ("PUT", f"/api/auth/orgs/{ORG}/teams/{TEAM}/members/{USER}"),
        ("DELETE", f"/api/auth/orgs/{ORG}/teams/{TEAM}/members/{USER}"),
    ]
    for path, body in WRITES:
        if path.endswith(f"/orgs/{ORG}/delete"):
            continue
        resp = client.post(path, json=body)
        assert resp.status_code == 200 and resp.json()["ok"] is True, path
    got = [(r.method, r.url.path.removeprefix("/accounts")) for r in calls]
    assert got == expected
    for request in calls:
        if request.method == "DELETE":
            assert request.url.params["by"] == "admin:ops"
        else:
            assert json.loads(request.content)["by"] == "admin:ops"
    assert json.loads(calls[1].content)["role"] == "member"
    assert json.loads(calls[5].content)["role"] == "admin"


def test_a_refused_change_says_why_and_a_bad_id_is_not_sent(sent):
    client, calls = sent
    _login(client)
    resp = client.post(f"/admin/api/orgs/{ORG}/delete", json={})
    assert (resp.status_code, resp.json()["detail"]) == (
        409,
        "Remove its members first.",
    )
    calls.clear()
    for path, body in [
        ("/admin/api/orgs/not-a-uuid/delete", {}),
        (f"/admin/api/orgs/{ORG}/members", {"user_id": "nobody", "role": "member"}),
        (f"/admin/api/orgs/{ORG}/teams/x/members/{USER}/remove", {}),
    ]:
        assert client.post(path, json=body).status_code == 404, path
    assert calls == []


def test_no_account_service_shows_no_organizations(sent, monkeypatch):
    client, _ = sent
    _login(client)
    monkeypatch.delenv("PLATFORM_SERVICE_URL")
    assert client.get("/admin/api/orgs").json()["available"] is False
    resp = client.post("/admin/api/orgs", json={"name": "Acme"})
    assert resp.status_code == 502
