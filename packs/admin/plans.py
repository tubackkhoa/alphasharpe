"""Users' plans and each plan's models and daily turns, read and changed
through the deployment's account service.

The account service is whatever ``PLATFORM_SERVICE_URL`` names (the accounts
pack, when it runs). It owns the plans; the dashboard only shows them and
sends the operator's change, with the service token as the server's own calls
to it do. Where nothing answers the plan routes, the dashboard shows no plans.
"""

from __future__ import annotations

import logging
import os
from typing import Any

import httpx

logger = logging.getLogger(__name__)

_TIMEOUT_S = 10.0


class PlansUnavailable(Exception):
    """The account service could not be asked, or has no plan routes."""


class PlanRefused(Exception):
    """The account service answered the change with a refusal."""

    def __init__(self, status: int, detail: str):
        super().__init__(detail)
        self.status = status
        self.detail = detail


def _base() -> str:
    return os.getenv("PLATFORM_SERVICE_URL", "").strip().rstrip("/")


def _headers() -> dict[str, str]:
    token = os.getenv("INTERNAL_SERVICE_TOKEN", "")
    return {"X-Service-Token": token} if token else {}


async def _send(method: str, path: str, body: dict | None = None) -> httpx.Response:
    base = _base()
    if not base:
        raise PlansUnavailable("PLATFORM_SERVICE_URL is not set")
    try:
        async with httpx.AsyncClient(timeout=_TIMEOUT_S) as client:
            return await client.request(
                method, f"{base}{path}", json=body, headers=_headers()
            )
    except httpx.HTTPError as exc:
        raise PlansUnavailable(type(exc).__name__) from None


async def overview() -> dict[str, Any]:
    """The plans and who is on which; ``available`` False where no account
    service serves them."""
    try:
        resp = await _send("GET", "/api/auth/plans")
    except PlansUnavailable as exc:
        return {"available": False, "reason": str(exc)}
    if resp.status_code != 200:
        return {"available": False, "reason": f"HTTP {resp.status_code}"}
    try:
        data = resp.json()
    except ValueError:
        return {"available": False, "reason": "unreadable answer"}
    return {"available": True, **data}


async def set_plan(user_id: str, plan: str, *, by: str) -> dict[str, Any]:
    resp = await _send(
        "PUT", f"/api/auth/plans/users/{user_id}", {"plan": plan, "by": by}
    )
    if resp.status_code == 200:
        return resp.json()
    try:
        detail = resp.json().get("detail")
    except ValueError:
        detail = None
    if resp.status_code in (400, 404):
        raise PlanRefused(resp.status_code, str(detail or "Refused"))
    raise PlansUnavailable(f"HTTP {resp.status_code}")


async def set_settings(
    plan_id: str, models: list[str] | str, daily_queries: int | None, *, by: str
) -> dict[str, Any]:
    """A plan's models (``"all"`` or names) and daily turns (None for no limit)."""
    resp = await _send(
        "PUT",
        f"/api/auth/plans/{plan_id}/settings",
        {"models": models, "daily_queries": daily_queries, "by": by},
    )
    if resp.status_code == 200:
        return resp.json()
    try:
        detail = resp.json().get("detail")
    except ValueError:
        detail = None
    if resp.status_code in (400, 422):
        raise PlanRefused(400, str(detail or "Refused"))
    raise PlansUnavailable(f"HTTP {resp.status_code}")
