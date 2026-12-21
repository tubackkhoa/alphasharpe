"""Invitations to an organization over HTTP.

- ``router``, the signed-in person's, under ``/api/v1/accounts``: their own
  organization (and whether they may invite), an organization manager's
  invitations (make, list, revoke), and redeeming a code, which the web app
  does once the person who opened an invitation link has signed in.
- ``operator_router``, under the account service's ``PREFIX`` and service
  token: the same invitations for the admin dashboard, for any organization.

An organization's manager is a member with the ``admin`` role
(``orgs.account_of``). A redeemed invitation that adds someone posts
``membership-changed`` for them, as the operator's changes do.
"""

from __future__ import annotations

import logging
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException
from fastapi.encoders import jsonable_encoder
from pydantic import BaseModel, ConfigDict, Field

from src.packs.accounts import invitations, notify, orgs
from src.packs.accounts.routes import PREFIX, require_service
from src.server.pack_api.http import CurrentUserId, pack_refusal

logger = logging.getLogger(__name__)

PACK = "accounts"

router = APIRouter(prefix="/api/v1/accounts", tags=["Accounts"])
operator_router = APIRouter(
    prefix=PREFIX,
    tags=["Accounts"],
    include_in_schema=False,
    dependencies=[Depends(require_service)],
)


class InvitationCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    #: One of the organization's teams the person also joins, as a member.
    team_id: str | None = None
    #: The organization role it grants.
    role: Literal["admin", "member"] = "member"
    #: How long it can be used.
    hours: int = Field(invitations.DEFAULT_HOURS, ge=1, le=invitations.MAX_HOURS)
    #: How many people can use it.
    max_uses: int = Field(invitations.DEFAULT_USES, ge=1, le=invitations.MAX_USES)


class OperatorInvitationCreate(InvitationCreate):
    #: Who made it, as the caller names them, for the record.
    by: str | None = None


class Redeem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: str = Field(max_length=64)


def _refused(exc: orgs.OrgRefused) -> HTTPException:
    if isinstance(exc, invitations.InvitationRefused):
        return pack_refusal(
            PACK,
            f"invitation_{exc.reason}",
            exc.message,
            status_code=exc.status,
            **exc.fields,
        )
    return HTTPException(status_code=exc.status, detail=exc.message)


async def _create(org_id: str, body: InvitationCreate, by: str) -> dict[str, Any]:
    try:
        row, code = await invitations.create(
            org_id,
            team_id=body.team_id,
            role=body.role,
            hours=body.hours,
            max_uses=body.max_uses,
            by=by,
        )
    except orgs.OrgRefused as exc:
        raise _refused(exc) from None
    logger.info(
        "accounts: invitation %s to organization %s made by %s (%s, %d uses)",
        row["id"],
        org_id,
        by,
        body.role,
        body.max_uses,
    )
    return jsonable_encoder(
        {"invitation": row, "code": code, "link": invitations.link(code)}
    )


async def _revoke(org_id: str, invitation_id: str, by: str | None) -> dict[str, Any]:
    try:
        await invitations.revoke(org_id, invitation_id, by=by)
    except orgs.OrgRefused as exc:
        raise _refused(exc) from None
    logger.info("accounts: invitation %s revoked by %s", invitation_id, by)
    return {"id": invitation_id, "revoked": True}


# -- the signed-in person's ----------------------------------------------------


async def _managed_org(user_id: str) -> orgs.OrgAccount:
    account = await orgs.account_of(user_id)
    if account is None or account.role != "admin":
        raise pack_refusal(
            PACK,
            "not_a_manager",
            "Only an organization's managers can invite people.",
            status_code=403,
        )
    return account


@router.get("/organization")
async def my_organization(user_id: CurrentUserId) -> dict[str, Any]:
    """``{org: {id, name} | null, role, teams, can_invite}``: the person's
    organization and their role in it; ``teams`` is every team of it for a
    manager (to invite into one), else only their own."""
    account = await orgs.account_of(user_id)
    if account is None:
        return {"org": None, "role": None, "teams": [], "can_invite": False}
    manager = account.role == "admin"
    teams = (
        await orgs.teams_of(account.org_id)
        if manager
        else [{"id": t.id, "name": t.name} for t in account.teams]
    )
    return {
        "org": {"id": account.org_id, "name": account.org_name},
        "role": account.role,
        "teams": teams,
        "can_invite": manager,
    }


@router.get("/invitations")
async def my_invitations(user_id: CurrentUserId) -> dict[str, Any]:
    """The open invitations of the organization the person manages."""
    account = await _managed_org(user_id)
    rows = await invitations.list_open(account.org_id)
    return jsonable_encoder({"invitations": rows})


@router.post("/invitations", status_code=201)
async def create_invitation(
    body: InvitationCreate, user_id: CurrentUserId
) -> dict[str, Any]:
    """``{invitation, code, link}``: the code is shown here only."""
    account = await _managed_org(user_id)
    return await _create(account.org_id, body, user_id)


@router.delete("/invitations/{invitation_id}")
async def revoke_invitation(
    invitation_id: str, user_id: CurrentUserId
) -> dict[str, Any]:
    account = await _managed_org(user_id)
    return await _revoke(account.org_id, invitation_id, user_id)


@router.post("/invitations/redeem")
async def redeem_invitation(body: Redeem, user_id: CurrentUserId) -> dict[str, Any]:
    """Join the organization an invitation is for: ``{org: {id, name}, team:
    {id, name} | null, role, joined, notified}``, ``joined`` false for
    someone already in it. Refused, adding no one: ``invitation_not_found``
    (404), ``invitation_revoked``, ``invitation_expired``,
    ``invitation_used_up`` (410), ``invitation_other_org`` (409), and
    ``invitation_not_ready`` (409) for someone whose sign-up has not yet
    written their user row, who asks again in a moment."""
    try:
        done = await invitations.redeem(body.code.strip(), user_id)
    except orgs.OrgRefused as exc:
        logger.info(
            "accounts: invitation refused for %s: %s",
            user_id,
            getattr(exc, "reason", exc.status),
        )
        raise _refused(exc) from None
    notified = await notify.membership_changed(user_id) if done.joined else True
    logger.info(
        "accounts: %s %s organization %s by invitation (notified: %s)",
        user_id,
        "joined" if done.joined else "already in",
        done.org_id,
        notified,
    )
    return {
        "org": {"id": done.org_id, "name": done.org_name},
        "team": {"id": done.team_id, "name": done.team_name} if done.team_id else None,
        "role": done.role,
        "joined": done.joined,
        "notified": notified,
    }


# -- the operator's ------------------------------------------------------------


@operator_router.get("/api/auth/orgs/{org_id}/invitations")
async def list_org_invitations(org_id: str) -> dict[str, Any]:
    return jsonable_encoder({"invitations": await invitations.list_open(org_id)})


@operator_router.post("/api/auth/orgs/{org_id}/invitations", status_code=201)
async def create_org_invitation(
    org_id: str, body: OperatorInvitationCreate
) -> dict[str, Any]:
    return await _create(org_id, body, body.by or "operator")


@operator_router.delete("/api/auth/orgs/{org_id}/invitations/{invitation_id}")
async def revoke_org_invitation(
    org_id: str, invitation_id: str, by: str | None = None
) -> dict[str, Any]:
    return await _revoke(org_id, invitation_id, by or "operator")
