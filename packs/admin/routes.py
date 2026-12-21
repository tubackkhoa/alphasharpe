"""The dashboard's page and its JSON, all under ``/admin``.

The page is one self-contained HTML file, so it ships with the server and
needs no web build. Every route 404s while ``ADMIN_USERNAME`` /
``ADMIN_PASSWORD`` are unset. Writes need the session cookie (SameSite=Strict)
and a JSON body, which a cross-site form cannot send.
"""

from __future__ import annotations

import asyncio
import logging
import uuid
from datetime import UTC, datetime
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.encoders import jsonable_encoder
from fastapi.responses import HTMLResponse, JSONResponse
from pydantic import BaseModel

from src.packs.admin import auth, orgs, plans, server_settings, store

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/admin", tags=["Admin"], include_in_schema=False)

_PAGE = Path(__file__).with_name("page.html")

_PAGE_HEADERS = {
    "Cache-Control": "no-store",
    "X-Robots-Tag": "noindex, nofollow",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Content-Security-Policy": (
        "default-src 'self'; "
        # Cloudflare injects its Web Analytics beacon into every page it proxies.
        "script-src 'self' 'unsafe-inline' https://static.cloudflareinsights.com; "
        "style-src 'unsafe-inline'; "
        "img-src 'self' https: data:; connect-src 'self'; frame-ancestors 'none'; "
        "base-uri 'none'; form-action 'self'"
    ),
}
_JSON_HEADERS = {"Cache-Control": "no-store"}


def _json_only(request: Request) -> None:
    if not request.headers.get("content-type", "").startswith("application/json"):
        raise HTTPException(status_code=415, detail="Send JSON")


def _user_id(user_id: str) -> str:
    try:
        return str(uuid.UUID(user_id))
    except ValueError:
        raise HTTPException(status_code=404, detail="No such user") from None


@router.get("", response_class=HTMLResponse)
@router.get("/", response_class=HTMLResponse, include_in_schema=False)
async def page() -> HTMLResponse:
    auth.require_enabled()
    return HTMLResponse(_PAGE.read_text(encoding="utf-8"), headers=_PAGE_HEADERS)


class Login(BaseModel):
    username: str
    password: str


@router.post("/login", dependencies=[Depends(_json_only)])
async def login(body: Login, request: Request) -> Response:
    creds = auth.require_enabled()
    client = auth.client_of(request)
    if await auth.locked(client):
        raise HTTPException(
            status_code=429, detail="Too many attempts. Try again in 15 minutes."
        )
    if not auth.check_password(creds, body.username, body.password):
        await auth.note_failure(client)
        logger.warning("admin: failed sign-in from %s", client)
        await asyncio.sleep(1)
        raise HTTPException(status_code=401, detail="Wrong username or password")
    await auth.clear_failures(client)
    logger.info("admin: signed in from %s", client)
    response = JSONResponse({"ok": True}, headers=_JSON_HEADERS)
    host = (request.headers.get("host") or "").split(":")[0]
    response.set_cookie(
        auth.COOKIE,
        auth.issue(creds),
        max_age=auth.SESSION_SECONDS,
        path=auth.COOKIE_PATH,
        httponly=True,
        samesite="strict",
        # Behind Cloudflare the origin sees http while the browser is on https.
        secure=host not in ("localhost", "127.0.0.1"),
    )
    return response


@router.post("/logout")
async def logout() -> Response:
    response = JSONResponse({"ok": True}, headers=_JSON_HEADERS)
    response.delete_cookie(auth.COOKIE, path=auth.COOKIE_PATH)
    return response


@router.get("/api/users", dependencies=[Depends(auth.require_admin)])
async def users() -> Response:
    data = await store.overview()
    data["generated_at"] = datetime.now(UTC)
    return JSONResponse(jsonable_encoder(data), headers=_JSON_HEADERS)


@router.post(
    "/api/users/{user_id}/sign-out",
    dependencies=[Depends(auth.require_admin), Depends(_json_only)],
)
async def sign_out(user_id: str, request: Request) -> Response:
    ended = await store.sign_out(_user_id(user_id))
    if ended is None:
        raise HTTPException(status_code=404, detail="No such account in Supabase Auth")
    logger.info(
        "admin: signed out %s (%d sessions) from %s",
        user_id,
        ended,
        auth.client_of(request),
    )
    return JSONResponse({"ok": True, "sessions_ended": ended}, headers=_JSON_HEADERS)


class Block(BaseModel):
    blocked: bool


@router.post(
    "/api/users/{user_id}/block",
    dependencies=[Depends(auth.require_admin), Depends(_json_only)],
)
async def block(user_id: str, body: Block, request: Request) -> Response:
    if not await store.set_blocked(_user_id(user_id), body.blocked):
        raise HTTPException(status_code=404, detail="No such account in Supabase Auth")
    logger.info(
        "admin: %s %s from %s",
        "blocked" if body.blocked else "unblocked",
        user_id,
        auth.client_of(request),
    )
    return JSONResponse({"ok": True, "blocked": body.blocked}, headers=_JSON_HEADERS)


@router.get("/api/plans", dependencies=[Depends(auth.require_admin)])
async def plans_overview() -> Response:
    return JSONResponse(await plans.overview(), headers=_JSON_HEADERS)


class PlanChoice(BaseModel):
    plan: str


@router.post(
    "/api/users/{user_id}/plan",
    dependencies=[Depends(auth.require_admin), Depends(_json_only)],
)
async def set_plan(user_id: str, body: PlanChoice, request: Request) -> Response:
    creds = auth.require_enabled()
    try:
        result = await plans.set_plan(
            _user_id(user_id), body.plan, by=f"admin:{creds[0]}"
        )
    except plans.PlanRefused as exc:
        raise HTTPException(status_code=exc.status, detail=exc.detail) from None
    except plans.PlansUnavailable as exc:
        raise HTTPException(
            status_code=502, detail=f"Account service unavailable ({exc})"
        ) from None
    logger.info(
        "admin: %s put on %s from %s", user_id, body.plan, auth.client_of(request)
    )
    return JSONResponse({"ok": True, **result}, headers=_JSON_HEADERS)


class PlanSettings(BaseModel):
    #: ``"all"`` or the names of the models the plan runs.
    models: list[str] | str
    #: Agent turns a UTC day; None for no limit.
    daily_queries: int | None = None


@router.post(
    "/api/plans/{plan_id}/settings",
    dependencies=[Depends(auth.require_admin), Depends(_json_only)],
)
async def set_plan_settings(
    plan_id: str, body: PlanSettings, request: Request
) -> Response:
    creds = auth.require_enabled()
    try:
        result = await plans.set_settings(
            plan_id, body.models, body.daily_queries, by=f"admin:{creds[0]}"
        )
    except plans.PlanRefused as exc:
        raise HTTPException(status_code=exc.status, detail=exc.detail) from None
    except plans.PlansUnavailable as exc:
        raise HTTPException(
            status_code=502, detail=f"Account service unavailable ({exc})"
        ) from None
    logger.info(
        "admin: plan %s set to models=%s daily_queries=%s from %s",
        plan_id,
        body.models,
        body.daily_queries,
        auth.client_of(request),
    )
    return JSONResponse({"ok": True, **result}, headers=_JSON_HEADERS)


# -- organizations: forwarded to the account service ---------------------------


def _uuid(value: str, noun: str) -> str:
    try:
        return str(uuid.UUID(value))
    except ValueError:
        raise HTTPException(status_code=404, detail=f"No such {noun}") from None


async def _org_change(method: str, path: str, body: dict | None = None) -> Response:
    try:
        result = await orgs.change(method, path, body)
    except orgs.OrgRefused as exc:
        raise HTTPException(status_code=exc.status, detail=exc.detail) from None
    except orgs.OrgsUnavailable as exc:
        raise HTTPException(
            status_code=502, detail=f"Account service unavailable ({exc})"
        ) from None
    return JSONResponse({"ok": True, **result}, headers=_JSON_HEADERS)


def _by() -> str:
    return f"admin:{auth.require_enabled()[0]}"


class OrgName(BaseModel):
    name: str


class OrgSeat(BaseModel):
    user_id: str
    role: str = "member"


@router.get("/api/orgs", dependencies=[Depends(auth.require_admin)])
async def orgs_overview() -> Response:
    return JSONResponse(await orgs.overview(), headers=_JSON_HEADERS)


@router.post(
    "/api/orgs", dependencies=[Depends(auth.require_admin), Depends(_json_only)]
)
async def create_org(body: OrgName, request: Request) -> Response:
    response = await _org_change("POST", "", {"name": body.name, "by": _by()})
    logger.info(
        "admin: organization %r made from %s", body.name, auth.client_of(request)
    )
    return response


@router.post(
    "/api/orgs/{org_id}/delete",
    dependencies=[Depends(auth.require_admin), Depends(_json_only)],
)
async def delete_org(org_id: str, request: Request) -> Response:
    org_id = _uuid(org_id, "organization")
    response = await _org_change("DELETE", f"/{org_id}?by={orgs.seg(_by())}")
    logger.info(
        "admin: organization %s deleted from %s", org_id, auth.client_of(request)
    )
    return response


@router.post(
    "/api/orgs/{org_id}/members",
    dependencies=[Depends(auth.require_admin), Depends(_json_only)],
)
async def put_org_member(org_id: str, body: OrgSeat, request: Request) -> Response:
    org_id, user_id = _uuid(org_id, "organization"), _user_id(body.user_id)
    response = await _org_change(
        "PUT", f"/{org_id}/members/{user_id}", {"role": body.role, "by": _by()}
    )
    logger.info(
        "admin: %s put in organization %s as %s from %s",
        user_id,
        org_id,
        body.role,
        auth.client_of(request),
    )
    return response


@router.post(
    "/api/orgs/{org_id}/members/{user_id}/remove",
    dependencies=[Depends(auth.require_admin), Depends(_json_only)],
)
async def remove_org_member(org_id: str, user_id: str, request: Request) -> Response:
    org_id, user_id = _uuid(org_id, "organization"), _user_id(user_id)
    response = await _org_change(
        "DELETE", f"/{org_id}/members/{user_id}?by={orgs.seg(_by())}"
    )
    logger.info(
        "admin: %s removed from organization %s from %s",
        user_id,
        org_id,
        auth.client_of(request),
    )
    return response


@router.post(
    "/api/orgs/{org_id}/teams",
    dependencies=[Depends(auth.require_admin), Depends(_json_only)],
)
async def create_team(org_id: str, body: OrgName, request: Request) -> Response:
    org_id = _uuid(org_id, "organization")
    response = await _org_change(
        "POST", f"/{org_id}/teams", {"name": body.name, "by": _by()}
    )
    logger.info(
        "admin: team %r made in %s from %s", body.name, org_id, auth.client_of(request)
    )
    return response


@router.post(
    "/api/orgs/{org_id}/teams/{team_id}/delete",
    dependencies=[Depends(auth.require_admin), Depends(_json_only)],
)
async def delete_team(org_id: str, team_id: str, request: Request) -> Response:
    org_id, team_id = _uuid(org_id, "organization"), _uuid(team_id, "team")
    response = await _org_change(
        "DELETE", f"/{org_id}/teams/{team_id}?by={orgs.seg(_by())}"
    )
    logger.info("admin: team %s deleted from %s", team_id, auth.client_of(request))
    return response


@router.post(
    "/api/orgs/{org_id}/teams/{team_id}/members",
    dependencies=[Depends(auth.require_admin), Depends(_json_only)],
)
async def put_team_member(
    org_id: str, team_id: str, body: OrgSeat, request: Request
) -> Response:
    org_id, team_id = _uuid(org_id, "organization"), _uuid(team_id, "team")
    user_id = _user_id(body.user_id)
    response = await _org_change(
        "PUT",
        f"/{org_id}/teams/{team_id}/members/{user_id}",
        {"role": body.role, "by": _by()},
    )
    logger.info(
        "admin: %s put in team %s as %s from %s",
        user_id,
        team_id,
        body.role,
        auth.client_of(request),
    )
    return response


@router.post(
    "/api/orgs/{org_id}/teams/{team_id}/members/{user_id}/remove",
    dependencies=[Depends(auth.require_admin), Depends(_json_only)],
)
async def remove_team_member(
    org_id: str, team_id: str, user_id: str, request: Request
) -> Response:
    org_id, team_id = _uuid(org_id, "organization"), _uuid(team_id, "team")
    user_id = _user_id(user_id)
    response = await _org_change(
        "DELETE",
        f"/{org_id}/teams/{team_id}/members/{user_id}?by={orgs.seg(_by())}",
    )
    logger.info(
        "admin: %s removed from team %s from %s",
        user_id,
        team_id,
        auth.client_of(request),
    )
    return response


@router.get("/api/server", dependencies=[Depends(auth.require_admin)])
async def server() -> Response:
    return JSONResponse(server_settings.current(), headers=_JSON_HEADERS)


class ServerModel(BaseModel):
    #: A manifest model name; None runs the base config's Background model.
    background: str | None = None
    #: A new key for that model's provider; None keeps the one set.
    key: str | None = None
    #: Whether the shared market briefs run; None leaves them as they are.
    briefs: bool | None = None


@router.post(
    "/api/server",
    dependencies=[Depends(auth.require_admin), Depends(_json_only)],
)
async def save_server(body: ServerModel, request: Request) -> Response:
    try:
        saved = await asyncio.to_thread(
            server_settings.save, body.background, body.key, body.briefs
        )
    except server_settings.SettingsError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    logger.info(
        "admin: Background model %s%s%s from %s",
        saved["background"] or "(base config)",
        ""
        if saved["briefs"] is None
        else f", market briefs {'on' if saved['briefs'] else 'off'}",
        f", {saved['key_written']} replaced" if saved["key_written"] else "",
        auth.client_of(request),
    )
    restarting = server_settings.restart_soon()
    return JSONResponse({"ok": True, "restarting": restarting}, headers=_JSON_HEADERS)
