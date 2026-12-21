"""Organizations, their members and their teams: ``account_orgs``,
``account_org_members``, ``account_teams`` and ``account_team_members``.

A user is in at most one organization, as ``admin`` or ``member``, and in any
of its teams, as ``admin`` or ``member`` there. The server never reads these
tables: it learns a user's organization and teams from ``validate``
(:func:`account_of`, :func:`blocks`) and a team's people from the roster route
(:func:`roster`).

Each write is one transaction and raises :class:`OrgRefused` for what the
caller asked wrongly. The ``put_*`` functions take an open connection and
write in its transaction, so a caller that grants a membership inside its own
(an invitation redeemed under its lock) writes it the same way. None of them tells the server: a
route that changes a membership sends ``notify.membership_changed`` for each
user it names once the transaction is committed.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Any, Literal

import psycopg
from psycopg.rows import dict_row, tuple_row

from src.server.pack_api.db import get_db_connection

Role = Literal["admin", "member"]
ROLES: tuple[str, ...] = ("admin", "member")
NAME_MAX = 120

#: The account contract version (``X-Account-Contract``) from which the server
#: reads each organization feature this service grants, and the ``teams`` block
#: (``src/server/services/account_contract.py``). A build declaring an older
#: version is sent only what it reads.
FEATURES_SINCE: dict[str, int] = {"teams": 1, "shared_workspaces": 3}
TEAMS_BLOCK_SINCE = 4


class OrgRefused(Exception):
    """A change the caller asked wrongly: ``status`` is the HTTP answer."""

    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


@dataclass(frozen=True)
class TeamSeat:
    id: str
    name: str
    role: Role


@dataclass(frozen=True)
class OrgAccount:
    """A user's place in their organization."""

    org_id: str
    org_name: str
    role: Role
    teams: tuple[TeamSeat, ...]


def new_id() -> str:
    return str(uuid.uuid4())


def _name(name: str) -> str:
    name = " ".join((name or "").split())
    if not name or len(name) > NAME_MAX:
        raise OrgRefused(400, f"A name is 1 to {NAME_MAX} characters.")
    return name


def _role(role: str) -> Role:
    if role not in ROLES:
        raise OrgRefused(400, "The role is admin or member.")
    return role  # type: ignore[return-value]


# -- read by validate and the roster -------------------------------------------


async def account_of(user_id: str) -> OrgAccount | None:
    """The user's organization, role and teams; None for a user in none."""
    async with get_db_connection() as conn, conn.cursor(row_factory=tuple_row) as cur:
        await cur.execute(
            """
            SELECT o.org_id, o.name, m.role, t.team_id, t.name, tm.role
              FROM account_org_members m
              JOIN account_orgs o ON o.org_id = m.org_id
              LEFT JOIN account_team_members tm
                ON tm.user_id = m.user_id AND tm.org_id = m.org_id
              LEFT JOIN account_teams t ON t.team_id = tm.team_id
             WHERE m.user_id = %s
             ORDER BY lower(t.name), t.team_id
            """,
            (user_id,),
        )
        rows = await cur.fetchall()
    if not rows:
        return None
    org_id, org_name, role = rows[0][:3]
    teams = tuple(
        TeamSeat(id=team_id, name=name, role=team_role)
        for *_, team_id, name, team_role in rows
        if team_id is not None
    )
    return OrgAccount(org_id=org_id, org_name=org_name, role=role, teams=teams)


def blocks(account: OrgAccount | None, contract: int | None) -> dict[str, Any]:
    """The organization blocks of a validate answer, as the server reads them
    at the account contract it declared; none for a user in no organization,
    or for a caller that declared none (it reads no blocks).

    Every member gets ``teams`` and ``shared_workspaces``: collaboration is
    not limited by plan. No ``policy`` layer is sent, so the deployment's
    policy alone applies, and creating a shared workspace is open to every
    member. ``groups`` is empty: this service keeps none, and the server reads
    none today.
    """
    if account is None or contract is None or contract < 1:
        return {}
    answer: dict[str, Any] = {
        "org": {"id": account.org_id, "name": account.org_name, "suspended": False},
        "groups": [],
        "features": {
            key: True for key, since in FEATURES_SINCE.items() if contract >= since
        },
    }
    if contract >= TEAMS_BLOCK_SINCE:
        answer["teams"] = [
            {"id": t.id, "name": t.name, "role": t.role} for t in account.teams
        ]
    return answer


async def roster(team_id: str, org_id: str) -> dict[str, Any] | None:
    """The team and its people in the shape ``shared_workspaces/teams.py``
    reads; None when ``org_id`` has no such team. Everyone listed is an
    active member: leaving the organization takes a person off its teams."""
    async with get_db_connection() as conn, conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(
            "SELECT team_id, name, org_id FROM account_teams"
            " WHERE team_id = %s AND org_id = %s",
            (team_id, org_id),
        )
        team = await cur.fetchone()
        if team is None:
            return None
        await cur.execute(
            """
            SELECT tm.user_id, u.name, u.email, tm.role
              FROM account_team_members tm
              LEFT JOIN users u ON u.user_id = tm.user_id
             WHERE tm.team_id = %s
             ORDER BY tm.added_at, tm.user_id
            """,
            (team_id,),
        )
        people = await cur.fetchall()
    return {
        "team": {
            "id": team["team_id"],
            "name": team["name"],
            "organization_id": team["org_id"],
        },
        "members": [{**p, "active": True} for p in people],
    }


async def teams_of(org_id: str) -> list[dict[str, Any]]:
    """The organization's teams (``id``, ``name``), by name."""
    async with get_db_connection() as conn, conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(
            "SELECT team_id AS id, name FROM account_teams WHERE org_id = %s"
            " ORDER BY lower(name), team_id",
            (org_id,),
        )
        return await cur.fetchall()


# -- the operator's view -------------------------------------------------------


async def overview() -> list[dict[str, Any]]:
    """Every organization, oldest first, with its members and its teams."""
    async with get_db_connection() as conn, conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(
            "SELECT org_id AS id, name, created_by, created_at FROM account_orgs"
            " ORDER BY created_at, org_id"
        )
        orgs = await cur.fetchall()
        await cur.execute(
            """
            SELECT m.org_id, m.user_id, u.email, u.name, m.role, m.added_by, m.added_at
              FROM account_org_members m
              LEFT JOIN users u ON u.user_id = m.user_id
             ORDER BY m.added_at, m.user_id
            """
        )
        members = await cur.fetchall()
        await cur.execute(
            "SELECT org_id, team_id AS id, name, created_by, created_at"
            " FROM account_teams ORDER BY lower(name), team_id"
        )
        teams = await cur.fetchall()
        await cur.execute(
            "SELECT team_id, user_id, role FROM account_team_members"
            " ORDER BY added_at, user_id"
        )
        seats = await cur.fetchall()
    by_org = {o["id"]: {**o, "members": [], "teams": []} for o in orgs}
    by_team: dict[str, dict[str, Any]] = {}
    for m in members:
        org = by_org.get(m.pop("org_id"))
        if org is not None:
            org["members"].append(m)
    for t in teams:
        org = by_org.get(t.pop("org_id"))
        if org is not None:
            by_team[t["id"]] = {**t, "members": []}
            org["teams"].append(by_team[t["id"]])
    for s in seats:
        team = by_team.get(s.pop("team_id"))
        if team is not None:
            team["members"].append(s)
    return list(by_org.values())


# -- the operator's changes ----------------------------------------------------


async def create_org(name: str, *, by: str | None) -> dict[str, Any]:
    name = _name(name)
    org_id = new_id()
    try:
        async with (
            get_db_connection() as conn,
            conn.cursor(row_factory=dict_row) as cur,
        ):
            await cur.execute(
                """
                INSERT INTO account_orgs (org_id, name, created_by)
                VALUES (%s, %s, %s)
                RETURNING org_id AS id, name, created_by, created_at
                """,
                (org_id, name, by),
            )
            return await cur.fetchone()
    except psycopg.errors.UniqueViolation:
        raise OrgRefused(409, f"An organization named {name} exists.") from None


async def delete_org(org_id: str) -> None:
    """Delete an organization with no members, with its teams."""
    async with (
        get_db_connection() as conn,
        conn.transaction(),
        conn.cursor(row_factory=tuple_row) as cur,
    ):
        await cur.execute(
            "SELECT 1 FROM account_orgs WHERE org_id = %s FOR UPDATE", (org_id,)
        )
        if await cur.fetchone() is None:
            raise OrgRefused(404, "No such organization.")
        await cur.execute(
            "SELECT count(*) FROM account_org_members WHERE org_id = %s", (org_id,)
        )
        if (await cur.fetchone())[0]:
            raise OrgRefused(409, "Remove its members first.")
        await cur.execute("DELETE FROM account_orgs WHERE org_id = %s", (org_id,))


async def put_member(
    conn: psycopg.AsyncConnection,
    org_id: str,
    user_id: str,
    role: str,
    *,
    by: str | None,
) -> Literal["added", "changed", "same"]:
    """Add ``user_id`` to ``org_id`` as ``role``, or set the role of someone
    already in it, in the transaction ``conn`` has open. Refused for an
    organization or a user that does not exist, and for someone in another
    organization (a user is in at most one)."""
    role = _role(role)
    async with conn.cursor(row_factory=tuple_row) as cur:
        return await _put_member(cur, org_id, user_id, role, by)


async def _put_member(cur, org_id: str, user_id: str, role: Role, by: str | None):
    await cur.execute(
        "SELECT 1 FROM account_orgs WHERE org_id = %s FOR SHARE", (org_id,)
    )
    if await cur.fetchone() is None:
        raise OrgRefused(404, "No such organization.")
    await cur.execute("SELECT 1 FROM users WHERE user_id = %s", (user_id,))
    if await cur.fetchone() is None:
        raise OrgRefused(404, "No such user.")
    await cur.execute(
        "SELECT org_id, role FROM account_org_members WHERE user_id = %s FOR UPDATE",
        (user_id,),
    )
    row = await cur.fetchone()
    if row is not None and row[0] != org_id:
        raise OrgRefused(409, "That person is in another organization.")
    if row is not None:
        if row[1] == role:
            return "same"
        await cur.execute(
            "UPDATE account_org_members SET role = %s WHERE user_id = %s",
            (role, user_id),
        )
        return "changed"
    await cur.execute(
        """
        INSERT INTO account_org_members (user_id, org_id, role, added_by)
        VALUES (%s, %s, %s, %s)
        ON CONFLICT (user_id) DO NOTHING
        RETURNING 1
        """,
        (user_id, org_id, role, by),
    )
    if await cur.fetchone() is None:
        # Added to an organization between the read and the write.
        raise OrgRefused(409, "That person is in another organization.")
    return "added"


async def set_member(
    org_id: str, user_id: str, role: str, *, by: str | None
) -> Literal["added", "changed", "same"]:
    async with get_db_connection() as conn, conn.transaction():
        return await put_member(conn, org_id, user_id, role, by=by)


async def remove_member(org_id: str, user_id: str) -> None:
    """Take ``user_id`` out of ``org_id`` and every team of it."""
    async with get_db_connection() as conn, conn.cursor(row_factory=tuple_row) as cur:
        await cur.execute(
            "DELETE FROM account_org_members WHERE org_id = %s AND user_id = %s"
            " RETURNING 1",
            (org_id, user_id),
        )
        if await cur.fetchone() is None:
            raise OrgRefused(404, "That person is not in this organization.")


async def create_team(org_id: str, name: str, *, by: str | None) -> dict[str, Any]:
    name = _name(name)
    try:
        async with (
            get_db_connection() as conn,
            conn.cursor(row_factory=dict_row) as cur,
        ):
            await cur.execute(
                """
                INSERT INTO account_teams (team_id, org_id, name, created_by)
                SELECT %s, org_id, %s, %s FROM account_orgs WHERE org_id = %s
                RETURNING team_id AS id, org_id, name, created_by, created_at
                """,
                (new_id(), name, by, org_id),
            )
            team = await cur.fetchone()
    except psycopg.errors.UniqueViolation:
        raise OrgRefused(409, f"The organization has a team named {name}.") from None
    if team is None:
        raise OrgRefused(404, "No such organization.")
    return team


async def delete_team(org_id: str, team_id: str) -> list[str]:
    """Delete a team no live shared workspace names; the people who were in
    it, whose teams have changed."""
    async with (
        get_db_connection() as conn,
        conn.transaction(),
        conn.cursor(row_factory=tuple_row) as cur,
    ):
        await cur.execute(
            "SELECT 1 FROM account_teams WHERE org_id = %s AND team_id = %s FOR UPDATE",
            (org_id, team_id),
        )
        if await cur.fetchone() is None:
            raise OrgRefused(404, "No such team.")
        await cur.execute(
            """
            SELECT count(*) FROM shared_workspaces s
              JOIN workspaces w ON w.workspace_id = s.workspace_id
             WHERE s.org_id = %s AND s.team_id = %s AND w.status <> 'deleted'
            """,
            (org_id, team_id),
        )
        if (await cur.fetchone())[0]:
            raise OrgRefused(
                409, "A shared workspace is open to this team. Change it first."
            )
        await cur.execute(
            "SELECT user_id FROM account_team_members WHERE team_id = %s", (team_id,)
        )
        people = [r[0] for r in await cur.fetchall()]
        await cur.execute("DELETE FROM account_teams WHERE team_id = %s", (team_id,))
    return people


async def put_team_member(
    conn: psycopg.AsyncConnection,
    org_id: str,
    team_id: str,
    user_id: str,
    role: str,
    *,
    by: str | None,
) -> Literal["added", "changed", "same"]:
    """Put ``user_id``, a member of ``org_id``, in one of its teams as
    ``role``, or set their role there, in the transaction ``conn`` has open."""
    role = _role(role)
    async with conn.cursor(row_factory=tuple_row) as cur:
        return await _put_team_member(cur, org_id, team_id, user_id, role, by)


async def _put_team_member(
    cur, org_id: str, team_id: str, user_id: str, role: Role, by: str | None
):
    await cur.execute(
        "SELECT 1 FROM account_teams WHERE org_id = %s AND team_id = %s",
        (org_id, team_id),
    )
    if await cur.fetchone() is None:
        raise OrgRefused(404, "No such team.")
    await cur.execute(
        "SELECT 1 FROM account_org_members WHERE org_id = %s AND user_id = %s"
        " FOR SHARE",
        (org_id, user_id),
    )
    if await cur.fetchone() is None:
        raise OrgRefused(409, "Add that person to the organization first.")
    await cur.execute(
        "SELECT role FROM account_team_members WHERE team_id = %s AND user_id = %s"
        " FOR UPDATE",
        (team_id, user_id),
    )
    row = await cur.fetchone()
    if row is not None and row[0] == role:
        return "same"
    await cur.execute(
        """
        INSERT INTO account_team_members (team_id, org_id, user_id, role, added_by)
        VALUES (%s, %s, %s, %s, %s)
        ON CONFLICT (team_id, user_id) DO UPDATE SET role = EXCLUDED.role
        """,
        (team_id, org_id, user_id, role, by),
    )
    return "added" if row is None else "changed"


async def set_team_member(
    org_id: str, team_id: str, user_id: str, role: str, *, by: str | None
) -> Literal["added", "changed", "same"]:
    async with get_db_connection() as conn, conn.transaction():
        return await put_team_member(conn, org_id, team_id, user_id, role, by=by)


async def remove_team_member(org_id: str, team_id: str, user_id: str) -> None:
    async with get_db_connection() as conn, conn.cursor(row_factory=tuple_row) as cur:
        await cur.execute(
            "DELETE FROM account_team_members"
            " WHERE org_id = %s AND team_id = %s AND user_id = %s RETURNING 1",
            (org_id, team_id, user_id),
        )
        if await cur.fetchone() is None:
            raise OrgRefused(404, "That person is not in this team.")
