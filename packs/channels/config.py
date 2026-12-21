"""What the gateway reads from the environment, and the service-token gate.

The gateway is a client of this server like any other: it reaches the
server's own routes over HTTP with the service token, so it reads the same
``INTERNAL_SERVICE_TOKEN`` the server checks, and finds the server where the
server's own calls to itself do (``SERVER_LOOPBACK_URL``, else the listener
``server.py`` names).
"""

from __future__ import annotations

import hmac
import os

from fastapi import Header, HTTPException

#: Where this pack's routes are mounted; ``CHANNEL_GATEWAY_URL`` is the
#: backend's address plus this.
ROUTE_PREFIX = "/api/v1/channels"


def service_token() -> str:
    return os.getenv("INTERNAL_SERVICE_TOKEN", "").strip()


def backend_url() -> str:
    """This server's own listener, for the gateway's calls to it."""
    return (
        os.getenv("SERVER_LOOPBACK_URL", "").strip()
        or os.getenv("LANGALPHA_LISTEN_URL", "").strip()
        or "http://127.0.0.1:8000"
    ).rstrip("/")


def matches(candidate: str | None, secret: str) -> bool:
    """Constant-time equality; an empty secret or candidate never matches."""
    return bool(
        secret
        and candidate
        and hmac.compare_digest(candidate.encode("utf-8"), secret.encode("utf-8"))
    )


async def service_user(
    x_service_token: str | None = Header(default=None),
    x_user_id: str | None = Header(default=None),
) -> str:
    """The user a call from this server names. Only the service token may
    call the gateway: it acts as any user, so nothing else reaches here."""
    if not matches(x_service_token, service_token()):
        raise HTTPException(status_code=401, detail="Service authentication required")
    if not x_user_id:
        raise HTTPException(status_code=401, detail="Missing X-User-Id")
    return x_user_id
