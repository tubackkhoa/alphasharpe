"""Telling the server a user's plan changed, as an outside auth service would:
``POST /api/v1/users/me/membership-changed`` with the service token, so the
user's cached membership is dropped and their next request reads the new plan
instead of waiting out the five-minute cache."""

from __future__ import annotations

import logging
import os

import httpx

logger = logging.getLogger(__name__)

PATH = "/api/v1/users/me/membership-changed"
_TIMEOUT_S = 5.0


def server_url() -> str:
    """This process's own listener, read as the server reads it
    (``SERVER_LOOPBACK_URL``, else the one ``server.py`` started on)."""
    for name in ("SERVER_LOOPBACK_URL", "LANGALPHA_LISTEN_URL"):
        value = os.getenv(name, "").strip()
        if value:
            return value.rstrip("/")
    return "http://127.0.0.1:8000"


async def membership_changed(user_id: str) -> bool:
    """Send the notice; whether the server took it. A notice that fails
    leaves the old plan cached for up to five minutes, never the change
    unsaved."""
    token = os.getenv("INTERNAL_SERVICE_TOKEN", "")
    if not token:
        logger.warning(
            "accounts: no INTERNAL_SERVICE_TOKEN, plan change for %s not announced",
            user_id,
        )
        return False
    try:
        async with httpx.AsyncClient(timeout=_TIMEOUT_S) as client:
            resp = await client.post(
                f"{server_url()}{PATH}",
                headers={"X-Service-Token": token, "X-User-Id": user_id},
            )
    except Exception as exc:
        logger.warning(
            "accounts: membership notice for %s failed: %s", user_id, type(exc).__name__
        )
        return False
    if resp.status_code >= 300:
        logger.warning(
            "accounts: membership notice for %s answered %d", user_id, resp.status_code
        )
        return False
    return True
