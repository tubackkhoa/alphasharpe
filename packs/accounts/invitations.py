"""Invitations to an organization: ``account_invitations``.

An organization's manager (a member with the ``admin`` role) or the operator
makes one; whoever opens its link and signs in joins the organization, as the
role it grants and in its team if it names one. It expires (seven days unless
asked otherwise), is used a set number of times (once unless asked otherwise)
and can be revoked.

The code is a credential: 12 characters drawn from 62 (about 71 bits, as the
server's share links), kept only as its SHA-256 and never logged; an
invitation is named in logs and in the manager's list by its id. Redeeming
locks the invitation's row, so two people redeeming a single-use code at the
same moment get one membership between them.

Each write is one transaction. Redeeming writes the membership with
``orgs.put_member`` in that transaction and tells nobody: the caller sends
``notify.membership_changed`` once it returns.
"""

from __future__ import annotations

import hashlib
import os
import re
import secrets
import string
from dataclasses import dataclass
from typing import Any, Literal

import psycopg
from psycopg.rows import dict_row

from src.packs.accounts import orgs
from src.server.pack_api.db import get_db_connection

CODE_LENGTH = 12
_ALPHABET = string.digits + string.ascii_letters
_CODE_RE = re.compile(rf"[0-9A-Za-z]{{{CODE_LENGTH}}}")

#: Defaults and bounds of a new invitation.
DEFAULT_HOURS = 7 * 24
MAX_HOURS = 30 * 24
DEFAULT_USES = 1
MAX_USES = 500

#: The query parameter of the link, which the web app keeps through sign-in.
LINK_PARAM = "invite"

Reason = Literal["not_found", "revoked", "expired", "used_up", "other_org", "not_ready"]


class InvitationRefused(orgs.OrgRefused):
    """An invitation that adds no one, and why: ``reason`` is the refusal's
    code for the client's own words, ``message`` the English."""

    def __init__(self, status: int, reason: Reason, message: str, **fields: str):
        super().__init__(status, message)
        self.reason = reason
        #: What the client's words for the reason may name.
        self.fields = fields


@dataclass(frozen=True)
class Redeemed:
    """Where redeeming put the person; ``joined`` False when they were
    already in the organization, which the invitation then leaves unused."""

    org_id: str
    org_name: str
    role: str
    team_id: str | None
    team_name: str | None
    joined: bool


def mint_code() -> str:
    return "".join(secrets.choice(_ALPHABET) for _ in range(CODE_LENGTH))


def code_hash(code: str) -> str:
    return hashlib.sha256(code.encode("ascii")).hexdigest()


def is_code(value: str) -> bool:
    """Whether ``value`` has the shape of a code, so a lookup is worth making."""
    return isinstance(value, str) and _CODE_RE.fullmatch(value) is not None


def app_url() -> str:
    """Where the web app is served, as the server reads it: ``PUBLIC_APP_URL``,
    else ``SERVER_BASE_URL`` (``src/config/env.py``)."""
    for name in ("PUBLIC_APP_URL", "SERVER_BASE_URL"):
        value = os.getenv(name, "").strip()
        if value:
            return value.rstrip("/")
    return "http://localhost:8000"


def link(code: str) -> str:
    return f"{app_url()}/?{LINK_PARAM}={code}"


_COLUMNS = """
    i.invitation_id AS id, i.org_id, i.team_id, t.name AS team_name, i.role,
    i.created_by, i.created_at, i.expires_at, i.max_uses, i.use_count,
    i.revoked_at
"""


async def create(
    org_id: str,
    *,
    team_id: str | None = None,
    role: str = "member",
    hours: int = DEFAULT_HOURS,
    max_uses: int = DEFAULT_USES,
    by: str | None,
) -> tuple[dict[str, Any], str]:
    """Make an invitation; it and its code, which is not kept and so is
    returned only here."""
    if role not in orgs.ROLES:
        raise orgs.OrgRefused(400, "The role is admin or member.")
    if not 1 <= hours <= MAX_HOURS:
        raise orgs.OrgRefused(400, f"An invitation lasts 1 to {MAX_HOURS} hours.")
    if not 1 <= max_uses <= MAX_USES:
        raise orgs.OrgRefused(400, f"An invitation is used 1 to {MAX_USES} times.")
    code = mint_code()
    invitation_id = orgs.new_id()
    try:
        async with (
            get_db_connection() as conn,
            conn.cursor(row_factory=dict_row) as cur,
        ):
            await cur.execute(
                """
                INSERT INTO account_invitations
                    (invitation_id, code_hash, org_id, team_id, role, created_by,
                     expires_at, max_uses)
                VALUES (%s, %s, %s, %s, %s, %s, now() + make_interval(hours => %s), %s)
                """,
                (
                    invitation_id,
                    code_hash(code),
                    org_id,
                    team_id or None,
                    role,
                    by,
                    hours,
                    max_uses,
                ),
            )
            await cur.execute(
                f"SELECT {_COLUMNS} FROM account_invitations i"
                " LEFT JOIN account_teams t ON t.team_id = i.team_id"
                " WHERE i.invitation_id = %s",
                (invitation_id,),
            )
            row = await cur.fetchone()
    except psycopg.errors.ForeignKeyViolation:
        raise orgs.OrgRefused(
            404,
            "No such team in this organization."
            if team_id
            else "No such organization.",
        ) from None
    return row, code


async def list_open(org_id: str) -> list[dict[str, Any]]:
    """The organization's invitations that can still be used, newest first."""
    async with get_db_connection() as conn, conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(
            f"""
            SELECT {_COLUMNS} FROM account_invitations i
              LEFT JOIN account_teams t ON t.team_id = i.team_id
             WHERE i.org_id = %s AND i.revoked_at IS NULL
               AND i.expires_at > now() AND i.use_count < i.max_uses
             ORDER BY i.created_at DESC, i.invitation_id
            """,
            (org_id,),
        )
        return await cur.fetchall()


async def revoke(org_id: str, invitation_id: str, *, by: str | None) -> None:
    """Revoke one of the organization's invitations; one already revoked
    stays as it was."""
    async with get_db_connection() as conn, conn.cursor() as cur:
        await cur.execute(
            """
            UPDATE account_invitations
               SET revoked_at = coalesce(revoked_at, now()),
                   revoked_by = coalesce(revoked_by, %s)
             WHERE org_id = %s AND invitation_id = %s
            RETURNING 1
            """,
            (by, org_id, invitation_id),
        )
        if await cur.fetchone() is None:
            raise orgs.OrgRefused(404, "No such invitation.")


async def redeem(code: str, user_id: str) -> Redeemed:
    """Put ``user_id`` in the invitation's organization (and team) and count
    the use, under the invitation's row lock. Someone already in that
    organization is answered as joined before, and the use is not counted."""
    if not is_code(code):
        raise _not_found()
    async with (
        get_db_connection() as conn,
        conn.transaction(),
        conn.cursor(row_factory=dict_row) as cur,
    ):
        await cur.execute(
            """
            SELECT i.invitation_id, i.org_id, o.name AS org_name, i.team_id,
                   t.name AS team_name, i.role, i.max_uses, i.use_count,
                   i.revoked_at IS NOT NULL AS revoked,
                   i.expires_at <= now() AS expired
              FROM account_invitations i
              JOIN account_orgs o ON o.org_id = i.org_id
              LEFT JOIN account_teams t ON t.team_id = i.team_id
             WHERE i.code_hash = %s
               FOR UPDATE OF i
            """,
            (code_hash(code),),
        )
        inv = await cur.fetchone()
        if inv is None:
            raise _not_found()
        await cur.execute("SELECT 1 FROM users WHERE user_id = %s", (user_id,))
        if await cur.fetchone() is None:
            # Just signed up: the app's sign-in has not written the user's
            # row yet (``POST /auth/sync``). The client asks again.
            raise InvitationRefused(
                409,
                "not_ready",
                "Your account is still being set up. Try again in a moment.",
            )
        await cur.execute(
            "SELECT m.org_id, o.name, m.role FROM account_org_members m"
            " JOIN account_orgs o ON o.org_id = m.org_id WHERE m.user_id = %s",
            (user_id,),
        )
        seat = await cur.fetchone()
        if seat is not None and seat["org_id"] == inv["org_id"]:
            return Redeemed(
                org_id=inv["org_id"],
                org_name=inv["org_name"],
                role=seat["role"],
                team_id=None,
                team_name=None,
                joined=False,
            )
        if inv["revoked"]:
            raise InvitationRefused(410, "revoked", "This invitation was revoked.")
        if inv["expired"]:
            raise InvitationRefused(410, "expired", "This invitation has expired.")
        if inv["use_count"] >= inv["max_uses"]:
            raise InvitationRefused(
                410, "used_up", "This invitation has already been used."
            )
        if seat is not None:
            raise InvitationRefused(
                409,
                "other_org",
                f"You are already in another organization ({seat['name']}). "
                "Leave it before you join another.",
                org_name=seat["name"],
            )
        by = f"invitation:{inv['invitation_id']}"
        await orgs.put_member(conn, inv["org_id"], user_id, inv["role"], by=by)
        if inv["team_id"]:
            await orgs.put_team_member(
                conn, inv["org_id"], inv["team_id"], user_id, "member", by=by
            )
        await cur.execute(
            "UPDATE account_invitations SET use_count = use_count + 1"
            " WHERE invitation_id = %s",
            (inv["invitation_id"],),
        )
    return Redeemed(
        org_id=inv["org_id"],
        org_name=inv["org_name"],
        role=inv["role"],
        team_id=inv["team_id"],
        team_name=inv["team_name"],
        joined=True,
    )


def _not_found() -> InvitationRefused:
    return InvitationRefused(
        404, "not_found", "This invitation link is not valid. Ask for a new one."
    )
