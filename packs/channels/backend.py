"""The gateway's calls to this server, over HTTP with the service token.

The gateway uses the server as any channel gateway would: it starts a turn
by posting the message to the thread routes and reads the answer off the
turn's SSE stream, and reads workspaces and files through the public
routes. A retransmit of a turn carries the same ``request_key``, and the
server answers it with the run it already started, whose stream is then
read again from its start.
"""

from __future__ import annotations

import json
import logging
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Any

import httpx

from src.packs.channels.config import backend_url, service_token

logger = logging.getLogger(__name__)

_TIMEOUT = httpx.Timeout(30.0, connect=5.0)
#: A turn's stream stays open as long as the turn runs; the server beats a
#: keepalive every few seconds, so a long silence means the stream is gone.
_STREAM_TIMEOUT = httpx.Timeout(connect=5.0, read=120.0, write=30.0, pool=10.0)


class BackendError(Exception):
    def __init__(
        self, message: str, status: int | None = None, detail: Any = None
    ) -> None:
        super().__init__(message)
        self.message = message
        self.status = status
        self.detail = detail


@dataclass(frozen=True)
class Frame:
    event: str
    data: dict[str, Any]


def _headers(user_id: str) -> dict[str, str]:
    return {"X-Service-Token": service_token(), "X-User-Id": user_id}


async def _json(method: str, path: str, user_id: str, **kwargs: Any) -> Any:
    async with httpx.AsyncClient(base_url=backend_url(), timeout=_TIMEOUT) as client:
        try:
            response = await client.request(
                method, path, headers=_headers(user_id), **kwargs
            )
        except httpx.HTTPError as e:
            raise BackendError(f"The server could not be reached: {e!r}") from e
    if response.status_code >= 400:
        raise BackendError(
            f"{method} {path} answered {response.status_code}",
            response.status_code,
            _detail(response),
        )
    return response.json() if response.content else None


def _detail(response: httpx.Response) -> Any:
    try:
        return response.json().get("detail")
    except (ValueError, AttributeError):
        return response.text[:300]


async def home_workspace(user_id: str) -> str:
    """The id of the user's Home, where the Chief of Staff answers."""
    data = await _json("POST", "/api/v1/workspaces/home", user_id)
    return str(data["workspace_id"])


async def vault_secret(user_id: str, name: str) -> str | None:
    """One secret from the user's vault, or None when they keep none by
    that name."""
    try:
        data = await _json("GET", f"/api/v1/mcp/vault/secrets/{name}/reveal", user_id)
    except BackendError as e:
        if e.status == 404:
            return None
        raise
    value = (data or {}).get("value")
    return value if isinstance(value, str) and value.strip() else None


async def workspaces(user_id: str) -> list[dict[str, str]]:
    """The user's workspaces, Home left out, in the order the app shows them."""
    data = await _json(
        "GET", "/api/v1/workspaces", user_id, params={"limit": 100, "sort_by": "custom"}
    )
    return [
        {"workspace_id": str(w["workspace_id"]), "name": str(w.get("name") or "")}
        for w in (data or {}).get("workspaces") or []
        if w.get("status") != "archived"
    ]


async def download(
    user_id: str, workspace_id: str, path: str, max_bytes: int
) -> tuple[bytes, str]:
    """A workspace file's bytes and type. Raises ``BackendError`` for one
    that can't be read or is larger than ``max_bytes``."""
    async with httpx.AsyncClient(
        base_url=backend_url(), timeout=_STREAM_TIMEOUT
    ) as client:
        try:
            async with client.stream(
                "GET",
                f"/api/v1/workspaces/{workspace_id}/files/download",
                params={"path": path, "attachment": "true"},
                headers=_headers(user_id),
            ) as response:
                if response.status_code != 200:
                    await response.aread()
                    reason = (
                        "not found"
                        if response.status_code == 404
                        else f"failed ({response.status_code})"
                    )
                    raise BackendError(reason, response.status_code)
                chunks: list[bytes] = []
                size = 0
                async for chunk in response.aiter_bytes():
                    size += len(chunk)
                    if size > max_bytes:
                        raise BackendError(
                            f"larger than {max_bytes // (1024 * 1024)} MB"
                        )
                    chunks.append(chunk)
                mime = response.headers.get("content-type", "application/octet-stream")
                return b"".join(chunks), mime.split(";", 1)[0].strip()
        except httpx.HTTPError as e:
            raise BackendError("could not be read from the workspace") from e


async def cancel(user_id: str, thread_id: str) -> bool:
    """Stop the thread's running answer; False when none was running."""
    try:
        outcome = await _json("POST", f"/api/v1/threads/{thread_id}/cancel", user_id)
    except BackendError as e:
        logger.info("[channels] cancel of %s answered %s", thread_id, e.status)
        return False
    return bool((outcome or {}).get("cancelled"))


async def _frames(response: httpx.Response) -> AsyncIterator[Frame]:
    event, lines = "message", []
    async for line in response.aiter_lines():
        if line == "":
            if lines:
                raw = "\n".join(lines)
                try:
                    data = json.loads(raw)
                except ValueError:
                    data = {"_raw": raw}
                yield Frame(event, data if isinstance(data, dict) else {"_raw": data})
            event, lines = "message", []
        elif line.startswith("event:"):
            event = line[6:].strip()
        elif line.startswith("data:"):
            lines.append(line[5:].lstrip())


async def turn(
    user_id: str, body: dict[str, Any], thread_id: str | None = None
) -> AsyncIterator[Frame]:
    """Start a turn and yield its stream's frames. A request the server
    already took (the same ``request_key``) is read from its run's stream
    instead, so a retried update follows the turn it started."""
    path = (
        f"/api/v1/threads/{thread_id}/messages"
        if thread_id
        else "/api/v1/threads/messages"
    )
    async with httpx.AsyncClient(
        base_url=backend_url(), timeout=_STREAM_TIMEOUT
    ) as client:
        async with client.stream(
            "POST", path, json=body, headers=_headers(user_id)
        ) as response:
            if response.status_code == 200:
                async for frame in _frames(response):
                    yield frame
                return
            await response.aread()
            detail = _detail(response)
        if (
            response.status_code == 409
            and isinstance(detail, dict)
            and detail.get("code") == "duplicate_request"
        ):
            again = detail.get("thread_id")
            run_id = detail.get("run_id")
            if again and run_id and not detail.get("steered"):
                yield Frame("metadata", {"thread_id": again, "run_id": run_id})
                async with client.stream(
                    "GET",
                    f"/api/v1/threads/{again}/messages/stream",
                    params={"run_id": run_id},
                    headers=_headers(user_id),
                ) as replay:
                    if replay.status_code == 200:
                        async for frame in _frames(replay):
                            yield frame
                        return
                    await replay.aread()
                    raise BackendError(
                        f"the earlier run's stream answered {replay.status_code}",
                        replay.status_code,
                    )
            # Taken as a steer into a running answer, which carries it.
            yield Frame("steered", detail)
            return
        raise BackendError(
            f"the turn was refused ({response.status_code})",
            response.status_code,
            detail,
        )
