"""The account service the server asks under ``PLATFORM_SERVICE_URL``.

Every route the server calls is here, under ``PREFIX``, so the deployment sets
``PLATFORM_SERVICE_URL`` to this process's own address plus ``PREFIX``.
``validate`` answers from the user's plan and, where the server declares the
account contract, the user's organization and teams (``orgs``); the team
roster and the operator's organization routes are in ``org_routes``. The
others answer as a deployment with no billing must: leases granted, nothing
charged, no connector found, reports logged.

Every route but the personal-access-token form of ``validate`` takes the
service token (``X-Service-Token``, ``INTERNAL_SERVICE_TOKEN``), which only the
server holds. None of them asks the server anything back, so a request of the
server's that waits on one of these never waits on itself.
"""

from __future__ import annotations

import asyncio
import hmac
import logging
import os
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict

from src.packs.accounts import notify, orgs, store
from src.packs.accounts.plans import (
    ALL_MODELS,
    Plan,
    manifest_models,
    plans,
    valid_daily_queries,
    valid_model_list,
)

logger = logging.getLogger(__name__)

PREFIX = "/accounts"

router = APIRouter(prefix=PREFIX, tags=["Accounts"], include_in_schema=False)

#: A lease the server may spend under for the whole turn: nothing is metered.
_LEASE_CEILING = 1e12
_LEASE_TTL_S = 3600
#: The multiplier bounds the server clamps to (``credit_gate_port``), echoed so
#: its boot check finds them equal.
_RATE_MULTIPLIER_MIN = 0.1
_RATE_MULTIPLIER_MAX = 100.0


def _token_ok(sent: str | None) -> bool:
    secret = os.getenv("INTERNAL_SERVICE_TOKEN", "")
    return bool(
        secret
        and sent
        and hmac.compare_digest(sent.encode("utf-8"), secret.encode("utf-8"))
    )


def require_service(request: Request) -> None:
    if not _token_ok(request.headers.get("X-Service-Token")):
        raise HTTPException(status_code=401, detail="Invalid service token")


def _user_header(request: Request) -> str:
    user_id = (request.headers.get("X-User-Id") or "").strip()
    if not user_id:
        raise HTTPException(status_code=400, detail="X-User-Id is required")
    return user_id


async def _body(request: Request) -> dict[str, Any]:
    if not await request.body():
        return {}
    try:
        body = await request.json()
    except ValueError:
        raise HTTPException(status_code=400, detail="Send JSON") from None
    return body if isinstance(body, dict) else {}


# -- validate ------------------------------------------------------------------


@router.post("/api/auth/validate")
async def validate(request: Request) -> dict[str, Any]:
    """The user's plan, as ``platform_client.call_validate`` and
    ``membership`` read it, with the ``quota`` block for ``check_quota``
    (for ``chat``, a refusal once the user has started the plan's turns for
    the day), the models the plan runs (``models``, left out for every
    model), and the organization blocks for the account contract the server
    declares (``X-Account-Contract``, sent once it reads organizations at all).

    A personal access token (``X-Api-Key`` and no service token) is never
    valid: this service issues none.
    """
    if not request.headers.get("X-Service-Token") and request.headers.get("X-Api-Key"):
        return {"valid": False, "user_id": None, "scopes": []}
    require_service(request)
    user_id = _user_header(request)
    body = await _body(request)
    plan = await store.plan_in_force(user_id)
    answer: dict[str, Any] = {
        "valid": True,
        "user_id": user_id,
        "plan": plan.id,
        "access_tier": plan.access_tier,
        "plan_display_name": plan.display_name,
        "scopes": list(plan.scopes),
    }
    if plan.models is not None:
        answer["models"] = list(plan.models)
    check = body.get("check_quota")
    quota = plan.quota(check if isinstance(check, str) else None)
    # A turn on the user's own key is not counted, so it is not refused.
    if quota is None and check == "chat" and body.get("byok") is not True:
        quota = await _daily_turns(user_id, plan)
    if quota is not None:
        answer["quota"] = quota
    contract = _declared_contract(request)
    if contract is not None:
        answer.update(orgs.blocks(await orgs.account_of(user_id), contract))
    return answer


def _declared_contract(request: Request) -> int | None:
    """The account contract version the server reads, None where it declared
    none (it then reads no organization blocks)."""
    try:
        return int(request.headers.get("X-Account-Contract", ""))
    except ValueError:
        return None


def _day_bounds(now: datetime) -> tuple[datetime, datetime]:
    """The UTC day ``now`` is in: its start and the next day's."""
    start = now.astimezone(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    return start, start + timedelta(days=1)


def _in_words(seconds: int) -> str:
    hours, minutes = divmod(max(seconds, 60) // 60, 60)
    return f"{hours} h {minutes} min" if hours else f"{minutes} min"


async def _daily_turns(user_id: str, plan: Plan) -> dict[str, Any] | None:
    """The ``chat`` refusal of a user who has started the plan's turns for the
    UTC day; None while they have turns left or the plan sets no limit.

    Counted from the rows the server writes per turn, not from these calls,
    which a turn may make more than once (``store.turns_since``)."""
    limit = plan.daily_queries
    if limit is None:
        return None
    start, resets = _day_bounds(datetime.now(UTC))
    used = await store.turns_since(user_id, start)
    if used < limit:
        return None
    wait = int((resets - datetime.now(UTC)).total_seconds()) + 1
    return {
        "allowed": False,
        "limit_type": "daily_query_limit",
        "message": (
            f"You have used today's {limit} queries on the {plan.display_name} plan. "
            f"They reset at 00:00 UTC, in {_in_words(wait)}."
        ),
        "retry_after": wait,
        "resets_at": resets.isoformat(),
        "used": used,
        "limit": limit,
    }


# -- the other calls the server makes ------------------------------------------


@router.post(
    "/api/auth/billing/leases/acquire", dependencies=[Depends(require_service)]
)
async def lease_acquire() -> dict[str, Any]:
    return {
        "granted": True,
        "ceiling_credits": _LEASE_CEILING,
        "expires_in_seconds": _LEASE_TTL_S,
    }


@router.post(
    "/api/auth/billing/leases/release", dependencies=[Depends(require_service)]
)
async def lease_release() -> dict[str, Any]:
    return {"released": True}


@router.get(
    "/api/auth/billing/leases/capability", dependencies=[Depends(require_service)]
)
async def lease_capability() -> dict[str, Any]:
    return {
        "enabled": True,
        "lease_ttl_seconds": _LEASE_TTL_S,
        "rate_multiplier_min": _RATE_MULTIPLIER_MIN,
        "rate_multiplier_max": _RATE_MULTIPLIER_MAX,
    }


@router.post("/api/auth/connectors/credential")
async def connector_credential() -> None:
    # No organization sets up a connector, so there is no credential to give.
    raise HTTPException(status_code=404, detail="No such connector")


@router.post("/api/auth/data-tokens/computer", dependencies=[Depends(require_service)])
async def data_token_mint() -> None:
    raise HTTPException(status_code=404, detail="This service issues no data tokens")


@router.post(
    "/api/auth/data-tokens/computer/revoke", dependencies=[Depends(require_service)]
)
async def data_token_revoke() -> dict[str, Any]:
    # Nothing was issued, so nothing stands to revoke: a 2xx, or the server
    # keeps the revocation owed and sends it again forever.
    return {"revoked": 0}


@router.post("/api/auth/connect/verify", dependencies=[Depends(require_service)])
async def connect_verify(request: Request) -> dict[str, Any]:
    """An outside app's consent: active, with what the user's plan grants.
    This service keeps no consents, so it never ends one."""
    body = await _body(request)
    sub = body.get("sub")
    if not isinstance(sub, str) or not sub:
        raise HTTPException(status_code=400, detail="sub is required")
    plan = await store.current_plan(sub)
    return {"active": True, "user_id": sub, "scopes": list(plan.scopes)}


def _log_report(kind: str, report_id: str, body: dict[str, Any]) -> None:
    logger.info(
        "accounts: %s %s from %s: %s",
        kind,
        report_id,
        body.get("user_id"),
        {
            k: body.get(k)
            for k in (
                "event",
                "source",
                "category",
                "thread_id",
                "run_id",
                "user_note",
                "note",
                "description",
                "trace_url",
            )
            if body.get(k)
        },
    )


@router.post(
    "/api/auth/reports", status_code=202, dependencies=[Depends(require_service)]
)
async def report(request: Request) -> dict[str, str]:
    """A bug report, feedback or a thumbs-down: written to the server log,
    where the operator reads it (``accounts: report``)."""
    body = await _body(request)
    _log_report("report", str(body.get("report_id")), body)
    return {"status": "accepted"}


@router.post(
    "/api/auth/reports/{report_id}/replies",
    status_code=202,
    dependencies=[Depends(require_service)],
)
async def report_reply(report_id: str, request: Request) -> dict[str, str]:
    _log_report("report reply", report_id, await _body(request))
    return {"status": "accepted"}


@router.post(
    "/api/auth/reports/{report_id}/withdraw", dependencies=[Depends(require_service)]
)
async def report_withdraw(report_id: str, request: Request) -> dict[str, str]:
    _log_report("report withdrawn", report_id, await _body(request))
    return {"status": "accepted"}


# -- the operator's: plans and who is on which ---------------------------------


def _models_json(models: object) -> list[str] | str:
    return ALL_MODELS if models is None else list(models)


def _plan_json(plan: Plan, row: dict[str, Any] | None = None) -> dict[str, Any]:
    """A plan as the file defines it, with what the operator set over it
    (``settings``: who and when, None where the file's defaults stand)."""
    if row is not None:
        plan = plan.with_settings(row["models"], row["daily_queries"])
    return {
        "id": plan.id,
        "display_name": plan.display_name,
        "access_tier": plan.access_tier,
        "scopes": list(plan.scopes),
        "quotas": dict(plan.quotas),
        "models": _models_json(plan.models),
        "daily_queries": plan.daily_queries,
        "settings": None
        if row is None
        else {
            "updated_by": row["updated_by"],
            "updated_at": row["updated_at"].isoformat() if row["updated_at"] else None,
        },
    }


@router.get("/api/auth/plans", dependencies=[Depends(require_service)])
async def list_plans() -> dict[str, Any]:
    """The plans, and every user put on one; a user not listed is on
    ``default``."""
    defined = plans()
    rows = await store.assignments()
    settings = await store.plan_settings()
    return {
        "default": defined.default,
        "plans": [_plan_json(p, settings.get(p.id)) for p in defined.ordered],
        "assignments": {
            uid: {
                **row,
                "updated_at": row["updated_at"].isoformat()
                if row["updated_at"]
                else None,
            }
            for uid, row in rows.items()
        },
    }


class PlanChange(BaseModel):
    model_config = ConfigDict(extra="forbid")

    plan: str
    #: Who made the change, as the caller names them, for the record.
    by: str | None = None


@router.put("/api/auth/plans/users/{user_id}", dependencies=[Depends(require_service)])
async def change_plan(user_id: str, body: PlanChange) -> dict[str, Any]:
    """Put a user on a plan, then tell the server so the change shows on the
    user's next request."""
    defined = plans()
    if body.plan not in defined.by_id:
        raise HTTPException(status_code=400, detail=f"No such plan: {body.plan}")
    if await store.set_plan(user_id, body.plan, by=body.by) is None:
        raise HTTPException(status_code=404, detail="No such user")
    notified = await notify.membership_changed(user_id)
    logger.info(
        "accounts: %s put on %s by %s (notified: %s)",
        user_id,
        body.plan,
        body.by,
        notified,
    )
    return {"user_id": user_id, "plan": body.plan, "notified": notified}


class PlanSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    #: ``"all"``, or the manifest's names of the models the plan runs, in the
    #: order a user's default is picked from.
    models: list[str] | str
    #: Agent turns a UTC day; None for no limit.
    daily_queries: int | None = None
    by: str | None = None


#: How many membership notices go out at once after a plan's settings change.
_NOTICES_AT_ONCE = 8


@router.put(
    "/api/auth/plans/{plan_id}/settings", dependencies=[Depends(require_service)]
)
async def change_plan_settings(plan_id: str, body: PlanSettings) -> dict[str, Any]:
    """Set a plan's models and daily turns, then tell the server about every
    user on the plan, so the change shows on each one's next request. A
    notice that fails leaves that user on the old settings for up to five
    minutes (the membership cache), never the change unsaved."""
    defined = plans()
    if plan_id not in defined.by_id:
        raise HTTPException(status_code=400, detail=f"No such plan: {plan_id}")
    if body.models == ALL_MODELS:
        models = None
    elif isinstance(body.models, list) and valid_model_list(body.models):
        unknown = sorted(set(body.models) - manifest_models())
        if unknown:
            raise HTTPException(
                status_code=400,
                detail=f"Not in the model catalog: {', '.join(unknown)}",
            )
        models = list(dict.fromkeys(body.models))
    else:
        raise HTTPException(
            status_code=400, detail='models is "all" or a list of model names'
        )
    if not valid_daily_queries(body.daily_queries):
        raise HTTPException(
            status_code=400, detail="daily_queries is empty or 0 or more"
        )
    await store.set_plan_settings(plan_id, models, body.daily_queries, by=body.by)
    users = await store.users_on(plan_id)
    gate = asyncio.Semaphore(_NOTICES_AT_ONCE)

    async def announce(user_id: str) -> bool:
        async with gate:
            return await notify.membership_changed(user_id)

    notified = sum(await asyncio.gather(*(announce(u) for u in users)))
    logger.info(
        "accounts: plan %s set to models=%s daily_queries=%s by %s (%d of %d users notified)",
        plan_id,
        _models_json(models),
        body.daily_queries,
        body.by,
        notified,
        len(users),
    )
    return {
        "plan": plan_id,
        "models": _models_json(models),
        "daily_queries": body.daily_queries,
        "users": len(users),
        "notified": notified,
    }
