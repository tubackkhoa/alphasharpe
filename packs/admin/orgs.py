"""Organizations, their members and teams, read and changed through the
deployment's account service, as ``plans`` reads and changes plans.

The account service (the accounts pack, at ``PLATFORM_SERVICE_URL``) owns
them and tells the server when a person's organization or teams change. The
dashboard shows them and sends the operator's changes, with the service
token. Where nothing answers ``GET /api/auth/orgs``, the dashboard shows no
organizations.
"""

from __future__ import annotations

from typing import Any
from urllib.parse import quote

from src.packs.admin.plans import PlanRefused, PlansUnavailable, _send

#: The account service could not be asked, or has no organization routes.
OrgsUnavailable = PlansUnavailable
#: The account service refused the change (``status``, ``detail``).
OrgRefused = PlanRefused


async def overview() -> dict[str, Any]:
    """Every organization; ``available`` False where no account service
    serves them."""
    try:
        resp = await _send("GET", "/api/auth/orgs")
    except OrgsUnavailable as exc:
        return {"available": False, "reason": str(exc)}
    if resp.status_code != 200:
        return {"available": False, "reason": f"HTTP {resp.status_code}"}
    try:
        data = resp.json()
    except ValueError:
        return {"available": False, "reason": "unreadable answer"}
    return {"available": True, **data}


async def change(method: str, path: str, body: dict | None = None) -> dict[str, Any]:
    """Send one change under ``/api/auth/orgs``; its answer. Raises
    :class:`OrgRefused` for the service's 4xx and :class:`OrgsUnavailable`
    for anything else."""
    resp = await _send(method, f"/api/auth/orgs{path}", body)
    if resp.status_code in (200, 201):
        return resp.json()
    try:
        detail = resp.json().get("detail")
    except (ValueError, AttributeError):
        detail = None
    if 400 <= resp.status_code < 500 and resp.status_code != 401:
        raise OrgRefused(resp.status_code, str(detail or "Refused"))
    raise OrgsUnavailable(f"HTTP {resp.status_code}")


def seg(value: str) -> str:
    return quote(value, safe="")
