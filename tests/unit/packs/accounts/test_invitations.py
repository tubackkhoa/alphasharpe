"""Invitations over HTTP: who may make them, the defaults a new one gets,
revoking, and redeeming as the web app does once the person has signed in,
with each refusal coded for the client's own words.

The store is faked here; its SQL, its lock and the refusals it decides run in
``tests/integration/test_accounts_invitations_db.py``.
"""

from __future__ import annotations

from datetime import datetime, timezone

import httpx
import pytest
from fastapi import FastAPI, Request

from src.packs.accounts import invitation_routes, invitations, notify, orgs, routes
from src.server.utils.api import get_current_user_id

pytestmark = pytest.mark.asyncio

TOKEN = "service-token-for-tests"
ORG = "0f0e0d0c-0000-4000-8000-000000000001"
TEAM = "0f0e0d0c-0000-4000-8000-0000000000aa"
LEAD = "0f0e0d0c-0000-4000-8000-00000000000a"
MEMBER = "0f0e0d0c-0000-4000-8000-00000000000b"
OUTSIDER = "0f0e0d0c-0000-4000-8000-00000000000d"
CODE = "Ab3dEf6hIj9k"
NOW = datetime(2026, 12, 21, tzinfo=timezone.utc)

ACCOUNTS = {
    LEAD: orgs.OrgAccount(org_id=ORG, org_name="Acme", role="admin", teams=()),
    MEMBER: orgs.OrgAccount(
        org_id=ORG,
        org_name="Acme",
        role="member",
        teams=(orgs.TeamSeat(id=TEAM, name="Semis", role="member"),),
    ),
}


@pytest.fixture
def store(monkeypatch):
    """The pack's tables, faked, with every write and notice recorded."""
    seen: dict[str, list] = {"create": [], "revoke": [], "redeem": [], "notified": []}
    redeem_answer: dict[str, object] = {}

    async def account_of(user_id):
        return ACCOUNTS.get(user_id)

    async def teams_of(org_id):
        return [{"id": TEAM, "name": "Semis"}] if org_id == ORG else []

    async def create(org_id, **kwargs):
        seen["create"].append((org_id, kwargs))
        row = {
            "id": "inv-1",
            "org_id": org_id,
            "team_id": kwargs["team_id"],
            "team_name": None,
            "role": kwargs["role"],
            "created_by": kwargs["by"],
            "created_at": NOW,
            "expires_at": NOW,
            "max_uses": kwargs["max_uses"],
            "use_count": 0,
            "revoked_at": None,
        }
        return row, CODE

    async def list_open(org_id):
        return []

    async def revoke(org_id, invitation_id, *, by):
        seen["revoke"].append((org_id, invitation_id, by))
        if invitation_id == "missing":
            raise orgs.OrgRefused(404, "No such invitation.")

    async def redeem(code, user_id):
        seen["redeem"].append((code, user_id))
        answer = redeem_answer.get("value")
        if isinstance(answer, Exception):
            raise answer
        return answer

    async def membership_changed(user_id):
        seen["notified"].append(user_id)
        return True

    monkeypatch.setattr(orgs, "account_of", account_of)
    monkeypatch.setattr(orgs, "teams_of", teams_of)
    monkeypatch.setattr(invitations, "create", create)
    monkeypatch.setattr(invitations, "list_open", list_open)
    monkeypatch.setattr(invitations, "revoke", revoke)
    monkeypatch.setattr(invitations, "redeem", redeem)
    monkeypatch.setattr(notify, "membership_changed", membership_changed)
    monkeypatch.setenv("PUBLIC_APP_URL", "https://app.example.test/")
    seen["answer"] = redeem_answer
    return seen


@pytest.fixture
def client(monkeypatch, store):
    monkeypatch.setenv("INTERNAL_SERVICE_TOKEN", TOKEN)
    app = FastAPI()
    app.include_router(invitation_routes.router)
    app.include_router(invitation_routes.operator_router)

    def signed_in(request: Request) -> str:
        return request.headers["X-Test-User"]

    app.dependency_overrides[get_current_user_id] = signed_in
    return httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://app.test"
    )


def _as(user_id: str) -> dict[str, str]:
    return {"X-Test-User": user_id}


# -- making them ---------------------------------------------------------------


async def test_a_manager_makes_an_invitation_with_the_defaults(client, store):
    resp = await client.post("/api/v1/accounts/invitations", json={}, headers=_as(LEAD))
    assert resp.status_code == 201
    body = resp.json()
    assert body["code"] == CODE
    assert body["link"] == f"https://app.example.test/?invite={CODE}"
    ((org_id, kwargs),) = store["create"]
    assert org_id == ORG
    assert kwargs == {
        "team_id": None,
        "role": "member",
        "hours": 7 * 24,
        "max_uses": 1,
        "by": LEAD,
    }


async def test_a_manager_picks_team_role_expiry_and_uses(client, store):
    resp = await client.post(
        "/api/v1/accounts/invitations",
        json={"team_id": TEAM, "role": "admin", "hours": 24, "max_uses": 10},
        headers=_as(LEAD),
    )
    assert resp.status_code == 201
    ((_, kwargs),) = store["create"]
    assert (kwargs["team_id"], kwargs["role"], kwargs["hours"], kwargs["max_uses"]) == (
        TEAM,
        "admin",
        24,
        10,
    )
    too_long = await client.post(
        "/api/v1/accounts/invitations",
        json={"hours": invitations.MAX_HOURS + 1},
        headers=_as(LEAD),
    )
    assert too_long.status_code == 422


@pytest.mark.parametrize("user_id", [MEMBER, OUTSIDER])
async def test_only_a_manager_makes_lists_or_revokes(client, store, user_id):
    for method, path in (
        ("POST", "/api/v1/accounts/invitations"),
        ("GET", "/api/v1/accounts/invitations"),
        ("DELETE", "/api/v1/accounts/invitations/inv-1"),
    ):
        resp = await client.request(
            method,
            path,
            json={} if method == "POST" else None,
            headers=_as(user_id),
        )
        assert resp.status_code == 403
        assert resp.json()["detail"]["code"] == "accounts.not_a_manager"
    assert store["create"] == [] and store["revoke"] == []


async def test_a_manager_revokes_one_of_the_organizations(client, store):
    resp = await client.delete("/api/v1/accounts/invitations/inv-1", headers=_as(LEAD))
    assert resp.json() == {"id": "inv-1", "revoked": True}
    assert store["revoke"] == [(ORG, "inv-1", LEAD)]
    missing = await client.delete(
        "/api/v1/accounts/invitations/missing", headers=_as(LEAD)
    )
    assert missing.status_code == 404


async def test_the_organization_read_says_who_may_invite(client):
    lead = (await client.get("/api/v1/accounts/organization", headers=_as(LEAD))).json()
    assert lead == {
        "org": {"id": ORG, "name": "Acme"},
        "role": "admin",
        "teams": [{"id": TEAM, "name": "Semis"}],
        "can_invite": True,
    }
    member = (
        await client.get("/api/v1/accounts/organization", headers=_as(MEMBER))
    ).json()
    assert (member["can_invite"], member["teams"]) == (
        False,
        [{"id": TEAM, "name": "Semis"}],
    )
    outsider = (
        await client.get("/api/v1/accounts/organization", headers=_as(OUTSIDER))
    ).json()
    assert outsider == {"org": None, "role": None, "teams": [], "can_invite": False}


async def test_the_operator_makes_and_revokes_for_any_organization(client, store):
    unsigned = await client.post(f"/accounts/api/auth/orgs/{ORG}/invitations", json={})
    assert unsigned.status_code == 401
    made = await client.post(
        f"/accounts/api/auth/orgs/{ORG}/invitations",
        json={"by": "admin", "max_uses": 3},
        headers={"X-Service-Token": TOKEN},
    )
    assert made.status_code == 201
    assert store["create"][0][1]["by"] == "admin"
    gone = await client.delete(
        f"/accounts/api/auth/orgs/{ORG}/invitations/inv-1",
        headers={"X-Service-Token": TOKEN},
    )
    assert gone.json()["revoked"] is True
    assert store["revoke"] == [(ORG, "inv-1", "operator")]


# -- redeeming -----------------------------------------------------------------


async def test_redeeming_joins_and_tells_the_server(client, store):
    store["answer"]["value"] = invitations.Redeemed(
        org_id=ORG,
        org_name="Acme",
        role="member",
        team_id=TEAM,
        team_name="Semis",
        joined=True,
    )
    resp = await client.post(
        "/api/v1/accounts/invitations/redeem",
        json={"code": f" {CODE} "},
        headers=_as(OUTSIDER),
    )
    assert resp.json() == {
        "org": {"id": ORG, "name": "Acme"},
        "team": {"id": TEAM, "name": "Semis"},
        "role": "member",
        "joined": True,
        "notified": True,
    }
    assert store["redeem"] == [(CODE, OUTSIDER)]
    assert store["notified"] == [OUTSIDER]


async def test_redeeming_when_already_in_tells_no_one(client, store):
    store["answer"]["value"] = invitations.Redeemed(
        org_id=ORG,
        org_name="Acme",
        role="member",
        team_id=None,
        team_name=None,
        joined=False,
    )
    resp = await client.post(
        "/api/v1/accounts/invitations/redeem", json={"code": CODE}, headers=_as(MEMBER)
    )
    assert (resp.json()["joined"], resp.json()["team"]) == (False, None)
    assert store["notified"] == []


@pytest.mark.parametrize(
    ("status", "reason"),
    [
        (404, "not_found"),
        (410, "revoked"),
        (410, "expired"),
        (410, "used_up"),
        (409, "other_org"),
        (409, "not_ready"),
    ],
)
async def test_a_refused_redemption_is_coded(client, store, status, reason):
    fields = {"org_name": "Other"} if reason == "other_org" else {}
    store["answer"]["value"] = invitations.InvitationRefused(
        status, reason, "Why.", **fields
    )
    resp = await client.post(
        "/api/v1/accounts/invitations/redeem", json={"code": CODE}, headers=_as(MEMBER)
    )
    assert resp.status_code == status
    assert resp.json()["detail"] == {
        "code": f"accounts.invitation_{reason}",
        "message": "Why.",
        **fields,
    }
    assert store["notified"] == []


def test_codes_are_unguessable_and_kept_as_a_hash():
    codes = {invitations.mint_code() for _ in range(200)}
    assert len(codes) == 200
    assert all(invitations.is_code(c) for c in codes)
    assert not invitations.is_code("short") and not invitations.is_code("x" * 13)
    assert len(invitations.code_hash(CODE)) == 64
    assert invitations.code_hash(CODE) != CODE


def test_the_link_is_the_apps_address_with_the_code(monkeypatch):
    monkeypatch.delenv("PUBLIC_APP_URL", raising=False)
    monkeypatch.setenv("SERVER_BASE_URL", "http://localhost:8009/")
    assert invitations.link(CODE) == f"http://localhost:8009/?invite={CODE}"


def test_the_pack_serves_the_invitation_routes():
    from src.packs.accounts.pack import PACK

    paths = {r.path for router in PACK.server.http().routers for r in router.routes}
    assert "/api/v1/accounts/invitations/redeem" in paths
    assert f"{routes.PREFIX}/api/auth/orgs/{{org_id}}/invitations" in paths
    assert "account_invitations" in PACK.server.tables
