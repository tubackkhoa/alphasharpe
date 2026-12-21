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

import hmac
import logging
import os
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict

from src.packs.accounts import notify, orgs, store
from src.packs.accounts.plans import Plan, plans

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
    ``membership`` read it, with the ``quota`` block for ``check_quota``, and
    the organization blocks for the account contract the server declares
    (``X-Account-Contract``, sent once it reads organizations at all).

    A personal access token (``X-Api-Key`` and no service token) is never
    valid: this service issues none.
    """
    if not request.headers.get("X-Service-Token") and request.headers.get("X-Api-Key"):
        return {"valid": False, "user_id": None, "scopes": []}
    require_service(request)
    user_id = _user_header(request)
    body = await _body(request)
    plan = await store.current_plan(user_id)
    answer: dict[str, Any] = {
        "valid": True,
        "user_id": user_id,
        "plan": plan.id,
        "access_tier": plan.access_tier,
        "plan_display_name": plan.display_name,
        "scopes": list(plan.scopes),
    }
    check = body.get("check_quota")
    quota = plan.quota(check if isinstance(check, str) else None)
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


def _plan_json(plan: Plan) -> dict[str, Any]:
    return {
        "id": plan.id,
        "display_name": plan.display_name,
        "access_tier": plan.access_tier,
        "scopes": list(plan.scopes),
        "quotas": dict(plan.quotas),
    }


@router.get("/api/auth/plans", dependencies=[Depends(require_service)])
async def list_plans() -> dict[str, Any]:
    """The plans, and every user put on one; a user not listed is on
    ``default``."""
    defined = plans()
    rows = await store.assignments()
    return {
        "default": defined.default,
        "plans": [_plan_json(p) for p in defined.ordered],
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
