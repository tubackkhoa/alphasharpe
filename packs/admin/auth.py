"""The dashboard's own sign-in: one operator account from the environment and
a signed cookie.

The cookie is ``<expiry>.<hmac>``, keyed by the configured credentials, so
changing the password ends every open admin session. Failed attempts are
counted in Redis per client and in total, so a guesser is slowed wherever the
request lands.
"""

from __future__ import annotations

import hashlib
import hmac
import os
import time

from fastapi import HTTPException, Request

from src.server.pack_api.cache import get_cache_client

COOKIE = "as_admin"
COOKIE_PATH = "/admin"
SESSION_SECONDS = 12 * 3600

#: Failures allowed per client, and in total, in one window.
_WINDOW = 15 * 60
_PER_CLIENT = 8
_TOTAL = 40


def credentials() -> tuple[str, str] | None:
    """The operator's username and password, or None while unset (dashboard off)."""
    user = os.getenv("ADMIN_USERNAME", "").strip()
    password = os.getenv("ADMIN_PASSWORD", "")
    if not user or not password:
        return None
    return user, password


def require_enabled() -> tuple[str, str]:
    creds = credentials()
    if creds is None:
        raise HTTPException(status_code=404, detail="Not Found")
    return creds


def _key(creds: tuple[str, str]) -> bytes:
    secret = os.getenv("ADMIN_SESSION_SECRET", "")
    material = f"alphasharpe-admin\0{creds[0]}\0{creds[1]}\0{secret}".encode()
    return hashlib.sha256(material).digest()


def _digest(value: str) -> bytes:
    return hashlib.sha256(value.encode()).digest()


def check_password(creds: tuple[str, str], username: str, password: str) -> bool:
    # Both compared in full, digest to digest, so timing says nothing of either.
    user_ok = hmac.compare_digest(_digest(username.strip()), _digest(creds[0]))
    pass_ok = hmac.compare_digest(_digest(password), _digest(creds[1]))
    return user_ok and pass_ok


def issue(creds: tuple[str, str], now: float | None = None) -> str:
    expires = int((now if now is not None else time.time()) + SESSION_SECONDS)
    sig = hmac.new(_key(creds), str(expires).encode(), hashlib.sha256).hexdigest()
    return f"{expires}.{sig}"


def valid(creds: tuple[str, str], token: str | None, now: float | None = None) -> bool:
    if not token or "." not in token:
        return False
    expires, sig = token.split(".", 1)
    if not expires.isdigit():
        return False
    good = hmac.new(_key(creds), expires.encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(sig, good):
        return False
    return int(expires) > (now if now is not None else time.time())


def require_admin(request: Request) -> None:
    """Route dependency: 404 while the dashboard is off, 401 without a session."""
    creds = require_enabled()
    if not valid(creds, request.cookies.get(COOKIE)):
        raise HTTPException(status_code=401, detail="Sign in to the admin dashboard")


def client_of(request: Request) -> str:
    """Who is asking, as Cloudflare or the proxy in front reports it."""
    for header in ("cf-connecting-ip", "x-forwarded-for", "x-real-ip"):
        value = request.headers.get(header)
        if value:
            return value.split(",")[0].strip()[:64]
    return request.client.host if request.client else "unknown"


def _fail_keys(client: str) -> tuple[str, str]:
    return f"admin:login:fail:{client}", "admin:login:fail:*all*"


async def locked(client: str) -> bool:
    cache = get_cache_client()
    mine, total = _fail_keys(client)
    return (
        int(await cache.get(mine) or 0) >= _PER_CLIENT
        or int(await cache.get(total) or 0) >= _TOTAL
    )


async def note_failure(client: str) -> None:
    cache = get_cache_client()
    for key in _fail_keys(client):
        await cache.set(key, int(await cache.get(key) or 0) + 1, ttl=_WINDOW)


async def clear_failures(client: str) -> None:
    await get_cache_client().delete(_fail_keys(client)[0])
