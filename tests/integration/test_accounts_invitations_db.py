"""The accounts pack's invitations against real PostgreSQL: made, listed and
revoked; redeemed into the organization and its team; refused when unknown,
revoked, expired, used up or for someone in another organization; and two
redemptions of a single-use code at the same moment granting one membership.

Runs only where the accounts pack is on disk and its chain is in the test
schema (``LANGALPHA_TEST_PACK_ROOTS=packs``, ``LANGALPHA_TEST_PACKS`` naming
``accounts``).
"""

from __future__ import annotations

import asyncio

import pytest
import pytest_asyncio

import src.packs as packs

pytestmark = [pytest.mark.integration, pytest.mark.asyncio(loop_scope="session")]

if "accounts" not in packs.available_packs():
    pytest.skip("the accounts pack is not on disk", allow_module_level=True)

# Imported here, before ``patched_get_db_connection`` sweeps the loaded modules
# for the pool's function, so the store's writes go to the test database.
from src.packs.accounts import invitations, orgs  # noqa: E402

LEAD = "a0100010-0000-4000-8000-0000000000a1"
NEW = "a0100010-0000-4000-8000-0000000000b2"
OTHER = "a0100010-0000-4000-8000-0000000000c3"
RACER_1 = "a0100010-0000-4000-8000-0000000000d4"
RACER_2 = "a0100010-0000-4000-8000-0000000000e5"


@pytest_asyncio.fixture(loop_scope="session")
async def acme(patched_get_db_connection, cleanup_tables, db_conn):
    async with db_conn.cursor() as cur:
        await cur.execute("SELECT to_regclass('account_invitations') AS t")
        if (await cur.fetchone())["t"] is None:
            pytest.skip("the accounts chain is not in the test schema")
        for uid in (LEAD, NEW, OTHER, RACER_1, RACER_2):
            await cur.execute(
                "INSERT INTO users (user_id, email) VALUES (%s, %s)",
                (uid, f"{uid[-2:]}@acme.test"),
            )
    org = await orgs.create_org("Acme", by="test")
    await orgs.set_member(org["id"], LEAD, "admin", by="test")
    team = await orgs.create_team(org["id"], "Semis", by="test")
    yield {"org": org["id"], "team": team["id"]}
    async with db_conn.cursor() as cur:
        await cur.execute("DELETE FROM account_org_members")
        await cur.execute("DELETE FROM account_orgs")


async def _refused(code: str, user_id: str) -> invitations.InvitationRefused:
    with pytest.raises(invitations.InvitationRefused) as caught:
        await invitations.redeem(code, user_id)
    return caught.value


async def test_an_invitation_adds_a_person_to_the_organization_and_team(acme, db_conn):
    row, code = await invitations.create(acme["org"], team_id=acme["team"], by=LEAD)
    assert invitations.is_code(code)
    assert (row["role"], row["max_uses"], row["use_count"], row["team_name"]) == (
        "member",
        1,
        0,
        "Semis",
    )
    # Seven days unless asked otherwise.
    days = (row["expires_at"] - row["created_at"]).total_seconds() / 86400
    assert 6.99 < days < 7.01
    # Only the hash is kept.
    async with db_conn.cursor() as cur:
        await cur.execute("SELECT code_hash FROM account_invitations")
        (kept,) = await cur.fetchall()
    assert kept["code_hash"] == invitations.code_hash(code) != code
    assert [r["id"] for r in await invitations.list_open(acme["org"])] == [row["id"]]

    done = await invitations.redeem(code, NEW)
    assert (done.org_id, done.org_name, done.role, done.team_name, done.joined) == (
        acme["org"],
        "Acme",
        "member",
        "Semis",
        True,
    )
    account = await orgs.account_of(NEW)
    assert account.org_id == acme["org"]
    assert [t.name for t in account.teams] == ["Semis"]
    # Used up, so no longer open; the same person again is told they are in.
    assert await invitations.list_open(acme["org"]) == []
    again = await invitations.redeem(code, NEW)
    assert again.joined is False
    assert (await _refused(code, OTHER)).reason == "used_up"
    assert await orgs.account_of(OTHER) is None


async def test_an_invitation_that_adds_no_one_says_why(acme, db_conn):
    assert (await _refused("ZZZZZZZZZZZZ", NEW)).reason == "not_found"
    assert (await _refused("not a code", NEW)).status == 404

    # Someone whose sign-up has not written their row yet is asked to retry.
    _, early = await invitations.create(acme["org"], by=LEAD)
    assert (await _refused(early, "a0100010-no-row-yet")).reason == "not_ready"
    (early_row,) = await invitations.list_open(acme["org"])
    assert early_row["use_count"] == 0
    await invitations.revoke(acme["org"], early_row["id"], by=LEAD)

    _, revoked = await invitations.create(acme["org"], by=LEAD)
    (row,) = await invitations.list_open(acme["org"])
    await invitations.revoke(acme["org"], row["id"], by=LEAD)
    await invitations.revoke(acme["org"], row["id"], by=LEAD)  # stays revoked
    with pytest.raises(orgs.OrgRefused):
        await invitations.revoke("another-org", row["id"], by=LEAD)
    assert (await _refused(revoked, NEW)).reason == "revoked"
    assert await invitations.list_open(acme["org"]) == []

    expired_row, expired = await invitations.create(acme["org"], by=LEAD)
    async with db_conn.cursor() as cur:
        await cur.execute(
            "UPDATE account_invitations SET expires_at = now() - interval '1 second'"
            " WHERE invitation_id = %s",
            (expired_row["id"],),
        )
    refused = await _refused(expired, NEW)
    assert (refused.status, refused.reason) == (410, "expired")

    other = await orgs.create_org("Other", by="test")
    await orgs.set_member(other["id"], OTHER, "member", by="test")
    _, open_code = await invitations.create(acme["org"], max_uses=5, by=LEAD)
    refused = await _refused(open_code, OTHER)
    assert (refused.status, refused.reason) == (409, "other_org")
    assert "Other" in refused.message
    assert refused.fields == {"org_name": "Other"}
    assert (await orgs.account_of(OTHER)).org_id == other["id"]
    assert await orgs.account_of(NEW) is None
    # A refusal counts no use.
    (still,) = await invitations.list_open(acme["org"])
    assert still["use_count"] == 0

    with pytest.raises(orgs.OrgRefused) as bad_team:
        await invitations.create(acme["org"], team_id="no-such-team", by=LEAD)
    assert bad_team.value.status == 404
    with pytest.raises(orgs.OrgRefused):
        await invitations.create(acme["org"], max_uses=0, by=LEAD)


async def test_two_redemptions_at_once_of_a_single_use_code_grant_one(acme):
    _, code = await invitations.create(acme["org"], by=LEAD)
    results = await asyncio.gather(
        invitations.redeem(code, RACER_1),
        invitations.redeem(code, RACER_2),
        return_exceptions=True,
    )
    joined = [r for r in results if isinstance(r, invitations.Redeemed)]
    refused = [r for r in results if isinstance(r, invitations.InvitationRefused)]
    assert len(joined) == 1 and len(refused) == 1
    assert refused[0].reason == "used_up"
    members = [await orgs.account_of(u) for u in (RACER_1, RACER_2)]
    assert sum(m is not None for m in members) == 1
