"""Organizations and teams over HTTP, under the same ``PREFIX`` and service
token as the rest of the account service (``routes``).

- The team roster, which the server asks for a shared workspace's team
  (``src/server/services/shared_workspaces/teams.py``).
- The operator's routes (the admin dashboard): list every organization, make
  one, delete an empty one, add or remove a member and set their role, make
  or delete a team and put people in it. Each change that moves a user's
  organization, role or teams then posts the server's ``membership-changed``
  for that user (``notify``), so their next request reads it: someone taken
  out loses the organization's shared workspaces at once rather than within
  the five-minute cache. The answer's ``notified`` says whether every notice
  was taken.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.encoders import jsonable_encoder
from pydantic import BaseModel, ConfigDict

from src.packs.accounts import notify, orgs
from src.packs.accounts.routes import PREFIX, require_service

logger = logging.getLogger(__name__)

router = APIRouter(
    prefix=PREFIX,
    tags=["Accounts"],
    include_in_schema=False,
    dependencies=[Depends(require_service)],
)


async def _announce(user_ids: list[str]) -> bool:
    """Tell the server each user's membership changed; whether every notice
    was taken. A notice that fails leaves the change to show within the
    five-minute cache."""
    if not user_ids:
        return True
    taken = await asyncio.gather(*(notify.membership_changed(u) for u in user_ids))
    return all(taken)


def _refused(exc: orgs.OrgRefused) -> HTTPException:
    return HTTPException(status_code=exc.status, detail=exc.message)


# -- the server's: a team's roster ---------------------------------------------


@router.get("/api/auth/teams/{team_id}/roster")
async def team_roster(team_id: str, org_id: str = Query("")) -> dict[str, Any]:
    """``{team: {id, name, organization_id}, members: [{user_id, name, email,
    role, active}]}``; 404 for a team ``org_id`` does not have."""
    found = await orgs.roster(team_id, org_id) if org_id else None
    if found is None:
        raise HTTPException(status_code=404, detail="No such team")
    return found


# -- the operator's ------------------------------------------------------------


class _Body(BaseModel):
    model_config = ConfigDict(extra="forbid")

    #: Who made the change, as the caller names them, for the record.
    by: str | None = None


class OrgCreate(_Body):
    name: str


class TeamCreate(_Body):
    name: str


class Seat(_Body):
    role: Literal["admin", "member"] = "member"


@router.get("/api/auth/orgs")
async def list_orgs() -> dict[str, Any]:
    """Every organization with its members (``user_id``, ``email``, ``name``,
    ``role``) and its teams (``id``, ``name``, ``members``: ``user_id``,
    ``role``)."""
    return jsonable_encoder({"orgs": await orgs.overview()})


@router.post("/api/auth/orgs", status_code=201)
async def create_org(body: OrgCreate) -> dict[str, Any]:
    try:
        org = await orgs.create_org(body.name, by=body.by)
    except orgs.OrgRefused as exc:
        raise _refused(exc) from None
    logger.info(
        "accounts: organization %s (%s) made by %s", org["id"], org["name"], body.by
    )
    return jsonable_encoder(org)


@router.delete("/api/auth/orgs/{org_id}")
async def delete_org(org_id: str, by: str | None = None) -> dict[str, Any]:
    """Delete an organization that has no members, with its teams."""
    try:
        await orgs.delete_org(org_id)
    except orgs.OrgRefused as exc:
        raise _refused(exc) from None
    logger.info("accounts: organization %s deleted by %s", org_id, by)
    return {"org_id": org_id, "deleted": True}


@router.put("/api/auth/orgs/{org_id}/members/{user_id}")
async def put_member(org_id: str, user_id: str, body: Seat) -> dict[str, Any]:
    """Add someone to the organization as ``role``, or set their role there.
    409 for someone in another organization."""
    try:
        outcome = await orgs.set_member(org_id, user_id, body.role, by=body.by)
    except orgs.OrgRefused as exc:
        raise _refused(exc) from None
    notified = await _announce([user_id] if outcome != "same" else [])
    logger.info(
        "accounts: %s %s in organization %s as %s by %s (notified: %s)",
        user_id,
        outcome,
        org_id,
        body.role,
        body.by,
        notified,
    )
    return {
        "user_id": user_id,
        "org_id": org_id,
        "role": body.role,
        "outcome": outcome,
        "notified": notified,
    }


@router.delete("/api/auth/orgs/{org_id}/members/{user_id}")
async def remove_member(
    org_id: str, user_id: str, by: str | None = None
) -> dict[str, Any]:
    """Take someone out of the organization and its teams. The server stops
    what they run in its shared workspaces on the notice."""
    try:
        await orgs.remove_member(org_id, user_id)
    except orgs.OrgRefused as exc:
        raise _refused(exc) from None
    notified = await _announce([user_id])
    logger.info(
        "accounts: %s removed from organization %s by %s (notified: %s)",
        user_id,
        org_id,
        by,
        notified,
    )
    return {"user_id": user_id, "org_id": org_id, "removed": True, "notified": notified}


@router.post("/api/auth/orgs/{org_id}/teams", status_code=201)
async def create_team(org_id: str, body: TeamCreate) -> dict[str, Any]:
    try:
        team = await orgs.create_team(org_id, body.name, by=body.by)
    except orgs.OrgRefused as exc:
        raise _refused(exc) from None
    logger.info(
        "accounts: team %s (%s) made in %s by %s",
        team["id"],
        team["name"],
        org_id,
        body.by,
    )
    return jsonable_encoder(team)


@router.delete("/api/auth/orgs/{org_id}/teams/{team_id}")
async def delete_team(
    org_id: str, team_id: str, by: str | None = None
) -> dict[str, Any]:
    """Delete a team no live shared workspace is open to (409 otherwise)."""
    try:
        people = await orgs.delete_team(org_id, team_id)
    except orgs.OrgRefused as exc:
        raise _refused(exc) from None
    notified = await _announce(people)
    logger.info("accounts: team %s deleted from %s by %s", team_id, org_id, by)
    return {"team_id": team_id, "deleted": True, "notified": notified}


@router.put("/api/auth/orgs/{org_id}/teams/{team_id}/members/{user_id}")
async def put_team_member(
    org_id: str, team_id: str, user_id: str, body: Seat
) -> dict[str, Any]:
    """Put a member of the organization in the team as ``role``, or set
    their role there; a team ``admin`` manages the shared workspaces open to
    the team."""
    try:
        outcome = await orgs.set_team_member(
            org_id, team_id, user_id, body.role, by=body.by
        )
    except orgs.OrgRefused as exc:
        raise _refused(exc) from None
    notified = await _announce([user_id] if outcome != "same" else [])
    logger.info(
        "accounts: %s %s in team %s as %s by %s (notified: %s)",
        user_id,
        outcome,
        team_id,
        body.role,
        body.by,
        notified,
    )
    return {
        "user_id": user_id,
        "team_id": team_id,
        "role": body.role,
        "outcome": outcome,
        "notified": notified,
    }


@router.delete("/api/auth/orgs/{org_id}/teams/{team_id}/members/{user_id}")
async def remove_team_member(
    org_id: str, team_id: str, user_id: str, by: str | None = None
) -> dict[str, Any]:
    try:
        await orgs.remove_team_member(org_id, team_id, user_id)
    except orgs.OrgRefused as exc:
        raise _refused(exc) from None
    notified = await _announce([user_id])
    logger.info(
        "accounts: %s removed from team %s by %s (notified: %s)",
        user_id,
        team_id,
        by,
        notified,
    )
    return {
        "user_id": user_id,
        "team_id": team_id,
        "removed": True,
        "notified": notified,
    }
