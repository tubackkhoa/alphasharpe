"""The accounts pack's organizations against real PostgreSQL: the store's
writes and refusals, the account ``validate`` builds from them, and a shared
workspace adding someone by email, which succeeds for a member of the
organization and fails for anyone else.

Runs only where the accounts pack is on disk and its chain is in the test
schema (``LANGALPHA_TEST_PACK_ROOTS=packs``, ``LANGALPHA_TEST_PACKS`` naming
``accounts``).
"""

from __future__ import annotations

import pytest
import pytest_asyncio
from fastapi import HTTPException

import src.packs as packs

pytestmark = [pytest.mark.integration, pytest.mark.asyncio(loop_scope="session")]

if "accounts" not in packs.available_packs():
    pytest.skip("the accounts pack is not on disk", allow_module_level=True)

# Imported here, before ``patched_get_db_connection`` sweeps the loaded modules
# for the pool's function, so the store's writes go to the test database.
from src.packs.accounts import orgs  # noqa: E402

ALICE = "a0090009-0000-4000-8000-0000000000a1"
BOB = "a0090009-0000-4000-8000-0000000000b2"
CAROL = "a0090009-0000-4000-8000-0000000000c3"


@pytest_asyncio.fixture(loop_scope="session")
async def people(patched_get_db_connection, cleanup_tables, db_conn):
    async with db_conn.cursor() as cur:
        await cur.execute("SELECT to_regclass('account_orgs') AS t")
        if (await cur.fetchone())["t"] is None:
            pytest.skip("the accounts chain is not in the test schema")
        for uid, email in (
            (ALICE, "alice@acme.test"),
            (BOB, "bob@acme.test"),
            (CAROL, "carol@else.test"),
        ):
            await cur.execute(
                "INSERT INTO users (user_id, email, name) VALUES (%s, %s, %s)",
                (uid, email, email.split("@")[0].title()),
            )
    yield
    async with db_conn.cursor() as cur:
        await cur.execute("DELETE FROM account_org_members")
        await cur.execute("DELETE FROM account_orgs")


async def test_a_person_is_in_one_organization_and_its_teams(people):
    acme = await orgs.create_org("Acme  Research", by="test")
    other = await orgs.create_org("Other", by="test")
    assert acme["name"] == "Acme Research"
    with pytest.raises(orgs.OrgRefused) as dup:
        await orgs.create_org("acme research", by="test")
    assert dup.value.status == 409

    assert await orgs.set_member(acme["id"], ALICE, "admin", by="test") == "added"
    assert await orgs.set_member(acme["id"], BOB, "member", by="test") == "added"
    assert await orgs.set_member(acme["id"], BOB, "member", by="test") == "same"
    assert await orgs.set_member(acme["id"], BOB, "admin", by="test") == "changed"
    with pytest.raises(orgs.OrgRefused) as elsewhere:
        await orgs.set_member(other["id"], BOB, "member", by="test")
    assert elsewhere.value.status == 409
    with pytest.raises(orgs.OrgRefused) as nobody:
        await orgs.set_member(acme["id"], "no-such-user", "member", by="test")
    assert nobody.value.status == 404

    team = await orgs.create_team(acme["id"], "Semis", by="test")
    with pytest.raises(orgs.OrgRefused) as outsider:
        await orgs.set_team_member(acme["id"], team["id"], CAROL, "member", by="test")
    assert outsider.value.status == 409
    assert (
        await orgs.set_team_member(acme["id"], team["id"], ALICE, "admin", by="t")
        == "added"
    )
    assert (
        await orgs.set_team_member(acme["id"], team["id"], BOB, "member", by="t")
        == "added"
    )
    assert (
        await orgs.set_team_member(acme["id"], team["id"], BOB, "admin", by="t")
        == "changed"
    )

    alice = await orgs.account_of(ALICE)
    assert (alice.org_id, alice.org_name, alice.role) == (
        acme["id"],
        "Acme Research",
        "admin",
    )
    assert [(t.id, t.name, t.role) for t in alice.teams] == [
        (team["id"], "Semis", "admin")
    ]
    assert await orgs.account_of(CAROL) is None

    roster = await orgs.roster(team["id"], acme["id"])
    assert roster["team"] == {
        "id": team["id"],
        "name": "Semis",
        "organization_id": acme["id"],
    }
    assert {
        (m["user_id"], m["email"], m["role"], m["active"]) for m in roster["members"]
    } == {
        (ALICE, "alice@acme.test", "admin", True),
        (BOB, "bob@acme.test", "admin", True),
    }
    assert await orgs.roster(team["id"], other["id"]) is None

    (listed,) = [o for o in await orgs.overview() if o["id"] == acme["id"]]
    assert {m["user_id"] for m in listed["members"]} == {ALICE, BOB}
    assert [t["name"] for t in listed["teams"]] == ["Semis"]

    with pytest.raises(orgs.OrgRefused) as busy:
        await orgs.delete_org(acme["id"])
    assert busy.value.status == 409

    # Leaving the organization leaves its teams; the person may then join another.
    await orgs.remove_member(acme["id"], BOB)
    assert await orgs.account_of(BOB) is None
    assert [
        m["user_id"] for m in (await orgs.roster(team["id"], acme["id"]))["members"]
    ] == [ALICE]
    assert await orgs.set_member(other["id"], BOB, "member", by="test") == "added"

    assert await orgs.delete_team(acme["id"], team["id"]) == [ALICE]
    assert (await orgs.account_of(ALICE)).teams == ()
    await orgs.remove_member(acme["id"], ALICE)
    await orgs.delete_org(acme["id"])
    with pytest.raises(orgs.OrgRefused) as gone:
        await orgs.remove_member(acme["id"], ALICE)
    assert gone.value.status == 404


async def test_a_team_a_shared_workspace_is_open_to_is_not_deleted(people, db_conn):
    import uuid

    acme = await orgs.create_org("Acme", by="test")
    team = await orgs.create_team(acme["id"], "Semis", by="test")
    ws = uuid.uuid4()
    holder = f"shared-{ws}"
    async with db_conn.cursor() as cur:
        await cur.execute(
            "INSERT INTO users (user_id, auth_provider) VALUES (%s, 'shared_workspace')",
            (holder,),
        )
        await cur.execute(
            "INSERT INTO workspaces (workspace_id, user_id, name, status)"
            " VALUES (%s, %s, 'w', 'running')",
            (ws, holder),
        )
        await cur.execute(
            "INSERT INTO shared_workspaces (workspace_id, holder_id, org_id, everyone,"
            " created_by, team_id, team_since) VALUES (%s, %s, %s, false, %s, %s, now())",
            (ws, holder, acme["id"], ALICE, team["id"]),
        )
    with pytest.raises(orgs.OrgRefused) as named:
        await orgs.delete_team(acme["id"], team["id"])
    assert named.value.status == 409
    async with db_conn.cursor() as cur:
        await cur.execute(
            "UPDATE workspaces SET status = 'deleted' WHERE workspace_id = %s", (ws,)
        )
    assert await orgs.delete_team(acme["id"], team["id"]) == []


async def test_a_shared_workspace_adds_a_member_by_email_and_not_an_outsider(
    people, monkeypatch
):
    from src.server.services import account, membership
    from src.server.services.account_contract import ACCOUNT_CONTRACT
    from src.server.services.shared_workspaces import service

    acme = await orgs.create_org("Acme", by="test")
    await orgs.set_member(acme["id"], ALICE, "admin", by="test")
    await orgs.set_member(acme["id"], BOB, "member", by="test")

    async def read_membership(user_id, **_kwargs):
        # What validate answers at the declared contract, kept as the
        # membership cache keeps it.
        return {
            "access_tier": 0,
            **orgs.blocks(await orgs.account_of(user_id), ACCOUNT_CONTRACT),
        }

    monkeypatch.setattr(membership, "teams_door_open", lambda: True)
    monkeypatch.setattr(membership, "read_membership", read_membership)

    assert (await service._resolve_person("bob@acme.test", acme["id"]))[
        "user_id"
    ] == BOB
    with pytest.raises(HTTPException) as refused:
        await service._resolve_person("carol@else.test", acme["id"])
    assert (refused.value.status_code, refused.value.detail["type"]) == (
        400,
        "member_not_found",
    )
    # Taken out of the organization, Bob can no longer be added.
    await orgs.remove_member(acme["id"], BOB)
    assert await account.active_in(BOB, acme["id"]) is False
    with pytest.raises(HTTPException):
        await service._resolve_person("bob@acme.test", acme["id"])
