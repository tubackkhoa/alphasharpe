"""Organizations and teams as the server reads them from the account service,
and the operator's changes to them.

The server's own callers run as in production, their HTTP client pointed at
the pack's routers over ASGI: ``validate`` at the account contract the server
declares, read by ``account_contract.parse_account``; the roster, read by
``shared_workspaces/teams.py``; and the account read that decides whether an
email address names someone a shared workspace may add. The tables are faked
here; their SQL runs in ``tests/integration/test_accounts_orgs_db.py``.
"""

from __future__ import annotations

from unittest.mock import AsyncMock

import httpx
import pytest
from fastapi import FastAPI, HTTPException

from src.packs.accounts import notify, org_routes, orgs, routes, store
from src.server.services import account, membership, platform_client
from src.server.services.account_contract import ACCOUNT_CONTRACT, parse_account
from src.server.services.shared_workspaces import service as shared_service
from src.server.services.shared_workspaces import teams
from tests.unit.server.services.test_account_contract import READABLE

TOKEN = "service-token-for-tests"
BASE = "http://accounts.test"
URL = f"{BASE}{routes.PREFIX}"
ORG = "0f0e0d0c-0000-4000-8000-000000000001"
TEAM = "0f0e0d0c-0000-4000-8000-0000000000aa"
MEMBER = "0f0e0d0c-0000-4000-8000-00000000000b"
TEAM_ADMIN = "0f0e0d0c-0000-4000-8000-00000000000c"
OUTSIDER = "0f0e0d0c-0000-4000-8000-00000000000d"

pytestmark = pytest.mark.asyncio

ACCOUNTS = {
    MEMBER: orgs.OrgAccount(
        org_id=ORG,
        org_name="Acme Research",
        role="member",
        teams=(orgs.TeamSeat(id=TEAM, name="Semis", role="member"),),
    ),
    TEAM_ADMIN: orgs.OrgAccount(
        org_id=ORG,
        org_name="Acme Research",
        role="admin",
        teams=(orgs.TeamSeat(id=TEAM, name="Semis", role="admin"),),
    ),
}
EMAILS = {
    "member@acme.test": MEMBER,
    "lead@acme.test": TEAM_ADMIN,
    "outsider@else.test": OUTSIDER,
}


@pytest.fixture
def directory(monkeypatch):
    """The pack's tables, faked: who is in the organization and the team, and
    every write the operator's routes ask for, with the notices sent."""
    asked: list[str] = []
    writes: list[tuple] = []
    changed: list[str] = []

    async def account_of(user_id):
        asked.append(user_id)
        return ACCOUNTS.get(user_id)

    async def roster(team_id, org_id):
        if (team_id, org_id) != (TEAM, ORG):
            return None
        return {
            "team": {"id": TEAM, "name": "Semis", "organization_id": ORG},
            "members": [
                {
                    "user_id": uid,
                    "name": None,
                    "email": email,
                    "role": role,
                    "active": True,
                }
                for email, uid, role in (
                    ("member@acme.test", MEMBER, "member"),
                    ("lead@acme.test", TEAM_ADMIN, "admin"),
                )
            ],
        }

    async def plan_of(_user_id):
        return None

    async def membership_changed(user_id):
        changed.append(user_id)
        return True

    def write(name, result=None):
        async def fake(*args, **kwargs):
            writes.append((name, args, kwargs))
            if isinstance(result, Exception):
                raise result
            return result

        monkeypatch.setattr(orgs, name, fake)

    monkeypatch.setattr(orgs, "account_of", account_of)
    monkeypatch.setattr(orgs, "roster", roster)
    monkeypatch.setattr(store, "plan_of", plan_of)
    monkeypatch.setattr(store, "settings_of", AsyncMock(return_value=None))
    monkeypatch.setattr(store, "turns_since", AsyncMock(return_value=0))
    monkeypatch.setattr(notify, "membership_changed", membership_changed)
    write("set_member", "added")
    write("remove_member")
    write("set_team_member", "changed")
    write("remove_team_member")
    write("delete_team", [MEMBER, TEAM_ADMIN])
    write("delete_org")
    return {"asked": asked, "writes": writes, "changed": changed, "write": write}


@pytest.fixture
def service(monkeypatch, directory):
    """The pack's routers behind the server's callers, gating on."""
    monkeypatch.setenv("INTERNAL_SERVICE_TOKEN", TOKEN)
    app = FastAPI()
    app.include_router(routes.router)
    app.include_router(org_routes.router)
    client = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=BASE)

    async def get_client():
        return client

    for module in (platform_client, teams):
        monkeypatch.setattr(module, "PLATFORM_SERVICE_URL", URL)
        monkeypatch.setattr(module, "get_http_client", get_client)
    monkeypatch.setattr("src.config.settings.PLATFORM_SERVICE_URL", URL)
    monkeypatch.setattr(platform_client, "HOST_MODE", "platform")
    return client


def _service_headers() -> dict[str, str]:
    return {"X-Service-Token": TOKEN}


# -- validate ------------------------------------------------------------------


async def test_a_member_gets_the_organization_its_teams_and_collaboration(service):
    answer = await platform_client.call_validate(
        MEMBER, account_contract=ACCOUNT_CONTRACT
    )
    read = parse_account(answer)
    assert read.org is not None
    assert (read.org.id, read.org.name, read.org.suspended) == (
        ORG,
        "Acme Research",
        False,
    )
    assert [(t.id, t.name, t.role) for t in read.teams] == [(TEAM, "Semis", "member")]
    assert dict(read.features) == {"teams": True, "shared_workspaces": True}
    assert read.groups == () and read.policy is None and read.connectors == ()
    assert answer["access_tier"] == 0  # the plan is answered as before


async def test_a_team_admin_is_read_as_the_teams_admin(service):
    answer = await platform_client.call_validate(
        TEAM_ADMIN, account_contract=ACCOUNT_CONTRACT
    )
    (team,) = parse_account(answer).teams
    assert (team.id, team.role) == (TEAM, "admin")


async def test_a_user_in_no_organization_gets_no_blocks(service):
    answer = await platform_client.call_validate(
        OUTSIDER, account_contract=ACCOUNT_CONTRACT
    )
    assert not set(answer) & set(membership.MEMBERSHIP_ACCOUNT_KEYS)
    assert parse_account(answer).org is None


async def test_a_server_that_declares_no_contract_is_sent_none_unread(
    service, directory
):
    answer = await platform_client.call_validate(MEMBER)
    assert not set(answer) & set(membership.MEMBERSHIP_ACCOUNT_KEYS)
    assert directory["asked"] == []


@pytest.mark.parametrize("contract", sorted(READABLE))
async def test_each_contract_is_sent_only_what_it_reads(service, contract):
    """What ``account_contract.py`` reads at each version
    (``test_account_contract.READABLE``): blocks, organization keys, features
    and team keys; and the answer parses."""
    answer = await platform_client.call_validate(TEAM_ADMIN, account_contract=contract)
    readable = READABLE[contract]
    sent = set(answer) & set(membership.MEMBERSHIP_ACCOUNT_KEYS)
    assert sent <= set(readable["blocks"])
    assert set(answer["org"]) <= set(readable["org"])
    assert set(answer["features"]) <= set(readable["features"])
    assert answer["features"]["teams"] is True
    assert ("shared_workspaces" in answer["features"]) == (contract >= 3)
    assert ("teams" in answer) == ("team" in readable)
    for team in answer.get("teams", []):
        assert set(team) <= set(readable["team"])
        assert team["role"] in readable["team_roles"]
    parse_account(answer)


async def test_blocks_name_every_feature_the_spec_turns_on():
    blocks = orgs.blocks(ACCOUNTS[MEMBER], ACCOUNT_CONTRACT)
    assert blocks["features"] == {"teams": True, "shared_workspaces": True}
    assert orgs.blocks(None, ACCOUNT_CONTRACT) == {}
    assert orgs.blocks(ACCOUNTS[MEMBER], None) == {}


# -- the account read a shared workspace makes ---------------------------------


@pytest.fixture
def door_open(service, monkeypatch):
    """The server's account read with the ``teams`` door open, answered by
    the pack as the cached membership is (``membership._ask_platform_membership``
    keeps the blocks as sent)."""

    async def read_membership(user_id, **_kwargs):
        result = await platform_client.call_validate(
            user_id, account_contract=ACCOUNT_CONTRACT
        )
        return {
            "access_tier": result["access_tier"],
            **{k: result[k] for k in membership.MEMBERSHIP_ACCOUNT_KEYS if k in result},
        }

    async def user_by_email(email):
        uid = EMAILS.get(email)
        return {"user_id": uid, "email": email} if uid else None

    monkeypatch.setattr(membership, "teams_door_open", lambda: True)
    monkeypatch.setattr(membership, "read_membership", read_membership)
    monkeypatch.setattr(shared_service.users_db, "user_by_email", user_by_email)


async def test_the_organization_turns_shared_workspaces_on_for_its_members(door_open):
    standing = await account.read_standing(MEMBER)
    assert standing.account.org.id == ORG
    assert standing.account.team_ids == frozenset({TEAM})
    assert await account.active_in(MEMBER, ORG) is True
    assert await account.active_in(OUTSIDER, ORG) is False
    assert (await account.read_standing(OUTSIDER)).account.org is None


async def test_a_member_is_added_by_email_and_an_outsider_is_not(door_open):
    person = await shared_service._resolve_person("member@acme.test", ORG)
    assert person["user_id"] == MEMBER
    for email in ("outsider@else.test", "nobody@acme.test"):
        with pytest.raises(HTTPException) as refused:
            await shared_service._resolve_person(email, ORG)
        assert refused.value.status_code == 400
        assert refused.value.detail["type"] == "member_not_found"


# -- the roster ----------------------------------------------------------------


async def test_the_roster_is_read_as_teams_py_reads_it(service):
    roster = await teams.read_roster(TEAM, ORG)
    assert (roster.id, roster.name, roster.org_id) == (TEAM, "Semis", ORG)
    assert {(m.user_id, m.role, m.active) for m in roster.members} == {
        (MEMBER, "member", True),
        (TEAM_ADMIN, "admin", True),
    }


async def test_a_team_of_another_organization_or_none_is_not_found(service):
    for team_id, org_id in ((TEAM, "another-org"), ("no-such-team", ORG)):
        with pytest.raises(teams.TeamNotFound):
            await teams.read_roster(team_id, org_id)


async def test_a_naming_admin_needs_a_team_they_are_in(service):
    seat = ACCOUNTS[TEAM_ADMIN].teams
    from src.server.services.account_contract import Team

    mine = tuple(Team(id=t.id, name=t.name, role=t.role) for t in seat)
    assert (await teams.require_nameable(mine, TEAM, ORG)).id == TEAM
    with pytest.raises(HTTPException) as refused:
        await teams.require_nameable((), TEAM, ORG)
    assert refused.value.status_code == 403


# -- the operator's routes ------------------------------------------------------


async def test_every_organization_route_needs_the_service_token(service):
    calls = [
        ("GET", f"/api/auth/teams/{TEAM}/roster?org_id={ORG}"),
        ("GET", "/api/auth/orgs"),
        ("POST", "/api/auth/orgs"),
        ("DELETE", f"/api/auth/orgs/{ORG}"),
        ("PUT", f"/api/auth/orgs/{ORG}/members/{MEMBER}"),
        ("DELETE", f"/api/auth/orgs/{ORG}/members/{MEMBER}"),
        ("POST", f"/api/auth/orgs/{ORG}/teams"),
        ("DELETE", f"/api/auth/orgs/{ORG}/teams/{TEAM}"),
        ("PUT", f"/api/auth/orgs/{ORG}/teams/{TEAM}/members/{MEMBER}"),
        ("DELETE", f"/api/auth/orgs/{ORG}/teams/{TEAM}/members/{MEMBER}"),
    ]
    for method, path in calls:
        resp = await service.request(method, f"{URL}{path}", json={})
        assert resp.status_code == 401, path
        resp = await service.request(
            method, f"{URL}{path}", json={}, headers={"X-Service-Token": "wrong"}
        )
        assert resp.status_code == 401, path


async def test_a_membership_change_clears_the_persons_cached_membership(
    service, directory
):
    """Each change that moves someone's organization, role or teams sends
    the server's ``membership-changed`` for them, so their next request reads
    it; a change that changes nothing sends none."""
    h = _service_headers()
    cases = [
        (
            "PUT",
            f"/api/auth/orgs/{ORG}/members/{MEMBER}",
            {"role": "admin", "by": "op"},
            [MEMBER],
        ),
        ("DELETE", f"/api/auth/orgs/{ORG}/members/{MEMBER}", None, [MEMBER]),
        (
            "PUT",
            f"/api/auth/orgs/{ORG}/teams/{TEAM}/members/{TEAM_ADMIN}",
            {"role": "admin"},
            [TEAM_ADMIN],
        ),
        (
            "DELETE",
            f"/api/auth/orgs/{ORG}/teams/{TEAM}/members/{TEAM_ADMIN}",
            None,
            [TEAM_ADMIN],
        ),
        ("DELETE", f"/api/auth/orgs/{ORG}/teams/{TEAM}", None, [MEMBER, TEAM_ADMIN]),
    ]
    for method, path, body, told in cases:
        directory["changed"].clear()
        resp = await service.request(method, f"{URL}{path}", json=body, headers=h)
        assert resp.status_code == 200, (path, resp.text)
        assert resp.json()["notified"] is True
        assert directory["changed"] == told, path

    directory["write"]("set_member", "same")
    directory["changed"].clear()
    resp = await service.put(
        f"{URL}/api/auth/orgs/{ORG}/members/{MEMBER}",
        json={"role": "member"},
        headers=h,
    )
    assert resp.json()["outcome"] == "same" and directory["changed"] == []


async def test_the_change_is_written_with_who_made_it(service, directory):
    await service.put(
        f"{URL}/api/auth/orgs/{ORG}/members/{MEMBER}",
        json={"role": "admin", "by": "admin:ops"},
        headers=_service_headers(),
    )
    name, args, kwargs = directory["writes"][-1]
    assert (name, args, kwargs) == (
        "set_member",
        (ORG, MEMBER, "admin"),
        {"by": "admin:ops"},
    )


async def test_a_refused_change_says_why_and_tells_no_one(service, directory):
    h = _service_headers()
    directory["write"](
        "set_member", orgs.OrgRefused(409, "That person is in another organization.")
    )
    resp = await service.put(
        f"{URL}/api/auth/orgs/{ORG}/members/{OUTSIDER}", json={}, headers=h
    )
    assert (resp.status_code, resp.json()["detail"]) == (
        409,
        "That person is in another organization.",
    )
    bad_role = await service.put(
        f"{URL}/api/auth/orgs/{ORG}/members/{MEMBER}", json={"role": "owner"}, headers=h
    )
    assert bad_role.status_code == 422
    directory["write"]("delete_org", orgs.OrgRefused(409, "Remove its members first."))
    assert (
        await service.delete(f"{URL}/api/auth/orgs/{ORG}", headers=h)
    ).status_code == 409
    assert directory["changed"] == []


async def test_the_operator_lists_organizations_and_makes_them(service, monkeypatch):
    async def overview():
        return [{"id": ORG, "name": "Acme Research", "members": [], "teams": []}]

    async def create_org(name, *, by):
        return {"id": ORG, "name": name, "created_by": by, "created_at": None}

    async def create_team(org_id, name, *, by):
        return {
            "id": TEAM,
            "org_id": org_id,
            "name": name,
            "created_by": by,
            "created_at": None,
        }

    monkeypatch.setattr(orgs, "overview", overview)
    monkeypatch.setattr(orgs, "create_org", create_org)
    monkeypatch.setattr(orgs, "create_team", create_team)
    h = _service_headers()
    listed = await service.get(f"{URL}/api/auth/orgs", headers=h)
    assert listed.json() == {
        "orgs": [{"id": ORG, "name": "Acme Research", "members": [], "teams": []}]
    }
    made = await service.post(f"{URL}/api/auth/orgs", json={"name": "Acme"}, headers=h)
    assert (made.status_code, made.json()["id"]) == (201, ORG)
    team = await service.post(
        f"{URL}/api/auth/orgs/{ORG}/teams", json={"name": "Semis"}, headers=h
    )
    assert (team.status_code, team.json()["org_id"]) == (201, ORG)


@pytest.mark.parametrize("name", ["", "   ", "x" * (orgs.NAME_MAX + 1)])
async def test_a_name_is_one_to_120_characters(name):
    with pytest.raises(orgs.OrgRefused) as refused:
        orgs._name(name)
    assert refused.value.status == 400


async def test_a_name_is_kept_with_its_spaces_collapsed():
    assert orgs._name("  Acme   Research ") == "Acme Research"
