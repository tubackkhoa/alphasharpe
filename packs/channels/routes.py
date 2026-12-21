"""The gateway's routes, all under ``/api/v1/channels``.

- ``/agent/*``: what this server calls as its channel gateway
  (``CHANNEL_GATEWAY_URL`` is the backend's address plus the prefix). Only
  the service token reaches them, since it acts as any user.
- ``/{app}/webhook`` and ``/{app}/webhook/{bot_id}``: where the app posts
  the deployment bot's updates and a user bot's, each checked by its bot's
  secret or signature. ``GET /whatsapp/webhook`` answers Meta's check of the
  address.
- ``/apps``: the signed-in person's linking and own bot, for the Settings
  panel.
"""

from __future__ import annotations

import json
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Request
from fastapi.responses import JSONResponse, PlainTextResponse

from src.packs.channels import apps, backend, bots, gateway, inbound, store
from src.packs.channels.apps import DEPLOYMENT, App, SendFailed
from src.packs.channels.apps.whatsapp import WHATSAPP
from src.packs.channels.config import ROUTE_PREFIX, service_user
from src.server.pack_api.http import CurrentUserId

router = APIRouter(prefix=ROUTE_PREFIX, tags=["Channels"])

ServiceUser = Annotated[str, Depends(service_user)]
_APP = Annotated[str, Path(pattern=r"^[a-z][a-z0-9-]{0,31}$")]


def _answered(call):
    """A gateway call whose refusals carry their own status and body."""

    async def run(*args: Any, **kwargs: Any) -> Any:
        try:
            return await call(*args, **kwargs)
        except gateway.Answer as e:
            return JSONResponse(status_code=e.status, content=e.body)

    return run


async def _body(request: Request, raw: bytes | None = None) -> dict[str, Any]:
    try:
        body = json.loads(raw) if raw is not None else await request.json()
    except ValueError as e:
        raise HTTPException(status_code=422, detail="The body is not JSON.") from e
    if not isinstance(body, dict):
        raise HTTPException(status_code=422, detail="The body must be a JSON object.")
    return body


# -- what the server calls ---------------------------------------------------------


@router.get("/agent/targets")
async def agent_targets(
    user_id: ServiceUser,
    turn_platform: str | None = Query(None),
    thread_id: str | None = Query(None),
    run_id: str | None = Query(None),
) -> dict[str, Any]:
    return await gateway.targets(user_id, turn_platform)


@router.post("/agent/send")
async def agent_send(user_id: ServiceUser, request: Request) -> dict[str, Any]:
    return await gateway.send(user_id, await _body(request))


@router.get("/agent/settings")
async def agent_settings(user_id: ServiceUser) -> dict[str, Any]:
    return await gateway.read_settings(user_id)


@router.put("/agent/settings")
async def agent_save_settings(user_id: ServiceUser, request: Request) -> Any:
    return await _answered(gateway.save_settings)(user_id, await _body(request))


@router.get("/agent/settings/available")
async def agent_available(user_id: ServiceUser) -> dict[str, Any]:
    return await gateway.available(user_id)


@router.post("/agent/check-target")
async def agent_check_target(user_id: ServiceUser, request: Request) -> dict[str, Any]:
    return await gateway.check_target(user_id, await _body(request))


@router.get("/agent/automation-targets")
async def agent_automation_targets(
    user_id: ServiceUser, workspace_id: str | None = Query(None)
) -> dict[str, Any]:
    return await gateway.automation_targets(user_id, workspace_id)


@router.put("/agent/automation-output")
async def agent_automation_output(user_id: ServiceUser, request: Request) -> Any:
    return await _answered(gateway.set_automation_output)(user_id, await _body(request))


@router.post("/agent/automation-runs")
async def agent_start_run(user_id: ServiceUser, request: Request) -> Any:
    return await _answered(gateway.start_run)(user_id, await _body(request))


@router.post("/agent/automation-runs/{execution_id}/finish")
async def agent_finish_run(
    execution_id: str, user_id: ServiceUser, request: Request
) -> Any:
    return await _answered(gateway.finish_run)(
        user_id, execution_id, await _body(request)
    )


@router.post("/agent/apps/{app}/cli")
async def agent_app_cli(app: _APP, user_id: ServiceUser) -> dict[str, Any]:
    return gateway.cli(app)


# -- the apps' webhooks ---------------------------------------------------------------


async def _webhook(app: str, bot_id: str, request: Request) -> dict[str, bool]:
    found = apps.get(app)
    if found is None or not found.configured():
        raise HTTPException(status_code=404, detail="Not found")
    bot = await bots.of_webhook(found, bot_id)
    if bot is None:
        raise HTTPException(status_code=404, detail="Not found")
    raw = await request.body()
    if not found.webhook_ok(
        bot, {k.lower(): v for k, v in request.headers.items()}, raw
    ):
        raise HTTPException(status_code=401, detail="Invalid webhook secret")
    await inbound.receive(found, bot, await _body(request, raw))
    return {"ok": True}


@router.get("/whatsapp/webhook", response_class=PlainTextResponse)
async def whatsapp_verify(request: Request) -> str:
    """Meta's check of the webhook address: the challenge echoed when the
    verify token matches."""
    challenge = WHATSAPP.verify(dict(request.query_params))
    if challenge is None:
        raise HTTPException(status_code=403, detail="Verification failed")
    return challenge


@router.post("/{app}/webhook")
async def webhook(app: _APP, request: Request) -> dict[str, bool]:
    """The deployment bot's update. Refused without its secret; answered at
    once, the update handled after."""
    return await _webhook(app, DEPLOYMENT, request)


@router.post("/{app}/webhook/{bot_id}")
async def user_bot_webhook(
    app: _APP, bot_id: Annotated[str, Path(pattern=r"^[0-9]{1,32}$")], request: Request
) -> dict[str, bool]:
    """A user's own bot's update, the bot named by its id."""
    return await _webhook(app, bot_id, request)


# -- linking, for the signed-in person ---------------------------------------------------


def _app(name: str) -> App:
    found = apps.get(name)
    if found is None or not found.configured():
        raise HTTPException(
            status_code=404, detail=f"{name} isn't available on this server."
        )
    return found


@router.get("/apps")
async def list_apps(user_id: CurrentUserId) -> dict[str, Any]:
    """Each app this deployment runs, with the person's account on it and
    the bot of their own, if they brought one."""
    linked = {row["app"]: row for row in await store.identities_of(user_id)}
    out = []
    for name, app in apps.configured().items():
        row = linked.get(name)
        own = await store.bot_of(user_id, name)
        out.append(
            {
                "app": name,
                "label": app.label,
                "deployment_bot": app.deployment_bot() is not None,
                "own_bots": bool(app.vault_secret)
                and bots.webhook_url(app, "0") is not None,
                "vault_secret": app.vault_secret,
                "own_bot": {"username": own["username"]} if own else None,
                "linked": (
                    {
                        "username": row["username"],
                        "display_name": row["display_name"],
                        "linked_at": row["linked_at"].isoformat(),
                        "own_bot": row["bot_id"] != DEPLOYMENT,
                    }
                    if row
                    else None
                ),
            }
        )
    return {"apps": out}


@router.post("/apps/{app}/link")
async def start_link(app: _APP, user_id: CurrentUserId) -> dict[str, Any]:
    """A one-time link to open in the app, which links the account that
    sends it to the person: through their own bot, else the deployment's."""
    try:
        return await inbound.new_code(user_id, _app(app))
    except bots.NoBot as e:
        raise HTTPException(status_code=409, detail=str(e)) from e
    except (SendFailed, backend.BackendError) as e:
        raise HTTPException(status_code=503, detail=e.message) from e


@router.delete("/apps/{app}/link")
async def unlink(app: _APP, user_id: CurrentUserId) -> dict[str, bool]:
    return {"unlinked": await store.unlink(user_id, app)}


@router.post("/apps/{app}/bot")
async def connect_bot(app: _APP, user_id: CurrentUserId) -> dict[str, Any]:
    """Use the bot whose token the person keeps in their vault, in place of
    the deployment's: it is registered and its webhook pointed here."""
    try:
        return await bots.connect(user_id, _app(app))
    except bots.NoBot as e:
        raise HTTPException(status_code=409, detail=str(e)) from e
    except (SendFailed, backend.BackendError) as e:
        raise HTTPException(status_code=503, detail=e.message) from e


@router.delete("/apps/{app}/bot")
async def disconnect_bot(app: _APP, user_id: CurrentUserId) -> dict[str, bool]:
    return {"removed": await bots.disconnect(user_id, _app(app))}
