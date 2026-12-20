"""The admin dashboard's own sign-in: off until configured, a signed session
cookie, and every user route behind it."""

from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

CREDS = ("ops", "correct horse battery staple")


@pytest.fixture
def client(monkeypatch):
    from src.packs.admin import auth, routes, store

    monkeypatch.setenv("ADMIN_USERNAME", CREDS[0])
    monkeypatch.setenv("ADMIN_PASSWORD", CREDS[1])
    failures: list[str] = []

    async def locked(client):
        return len(failures) >= 3

    async def note_failure(client):
        failures.append(client)

    async def clear_failures(client):
        failures.clear()

    async def overview():
        return {"auth_db": True, "auth_error": None, "users": [{"id": "u1"}]}

    async def set_blocked(user_id, blocked):
        return user_id == "6f1d0c8e-3d1b-4a51-9a3e-1f2b3c4d5e6f"

    async def no_sleep(_):
        return None

    monkeypatch.setattr(auth, "locked", locked)
    monkeypatch.setattr(auth, "note_failure", note_failure)
    monkeypatch.setattr(auth, "clear_failures", clear_failures)
    monkeypatch.setattr(store, "overview", overview)
    monkeypatch.setattr(store, "set_blocked", set_blocked)
    monkeypatch.setattr(routes.asyncio, "sleep", no_sleep)
    app = FastAPI()
    app.include_router(routes.router)
    return TestClient(app, base_url="http://localhost")


def _login(client, password=CREDS[1]):
    return client.post(
        "/admin/login", json={"username": CREDS[0], "password": password}
    )


def test_off_until_both_credentials_are_set(client, monkeypatch):
    monkeypatch.delenv("ADMIN_PASSWORD")
    assert client.get("/admin").status_code == 404
    assert _login(client).status_code == 404
    assert client.get("/admin/api/users").status_code == 404


def test_page_is_served_without_a_session_but_data_is_not(client):
    page = client.get("/admin")
    assert page.status_code == 200
    assert "frame-ancestors 'none'" in page.headers["content-security-policy"]
    assert client.get("/admin/api/users").status_code == 401


def test_sign_in_sets_a_session_that_opens_the_data(client):
    assert _login(client, "wrong").status_code == 401
    response = _login(client)
    assert response.status_code == 200
    cookie = response.headers["set-cookie"]
    assert (
        "HttpOnly" in cookie and "SameSite=strict" in cookie and "Path=/admin" in cookie
    )
    assert client.get("/admin/api/users").json()["users"] == [{"id": "u1"}]


def test_repeated_failures_lock_the_sign_in(client):
    for _ in range(3):
        assert _login(client, "wrong").status_code == 401
    assert _login(client).status_code == 429


def test_writes_need_json_and_a_known_uuid(client):
    _login(client)
    known = "6f1d0c8e-3d1b-4a51-9a3e-1f2b3c4d5e6f"
    assert (
        client.post(
            f"/admin/api/users/{known}/block", content="blocked=true"
        ).status_code
        == 415
    )
    assert (
        client.post(f"/admin/api/users/{known}/block", json={"blocked": True}).json()[
            "blocked"
        ]
        is True
    )
    assert (
        client.post(
            "/admin/api/users/not-a-uuid/block", json={"blocked": True}
        ).status_code
        == 404
    )


def test_session_token_is_bound_to_credentials_and_expiry():
    from src.packs.admin import auth

    token = auth.issue(CREDS, now=1000)
    assert auth.valid(CREDS, token, now=1001)
    assert not auth.valid(CREDS, token, now=1000 + auth.SESSION_SECONDS + 1)
    assert not auth.valid((CREDS[0], "a new password"), token, now=1001)
    expires, sig = token.split(".")
    assert not auth.valid(CREDS, f"{int(expires) + 999}.{sig}", now=1001)
    assert not auth.valid(CREDS, None)
