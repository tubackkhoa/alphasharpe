"""Redis TTL cache for economic calendar reads.

Short-lived, unlike the earnings cache: an actual value lands on its release,
and a reader looking at the calendar then expects to see it within minutes.
"""

from __future__ import annotations

import json
import logging
from typing import Any

from src.utils.cache.redis_cache import get_cache_client

logger = logging.getLogger(__name__)

_TTL = 600  # 10 minutes


def _cache_key(from_date: str, to_date: str) -> str:
    return f"economic:v1:{from_date}:{to_date}"


async def get(from_date: str, to_date: str) -> list[dict[str, Any]] | None:
    try:
        raw = await get_cache_client().get(_cache_key(from_date, to_date))
        if raw is not None:
            return json.loads(raw)
    except Exception:
        logger.debug("economic_cache.get.miss", exc_info=True)
    return None


async def put(data: list[dict[str, Any]], from_date: str, to_date: str) -> None:
    try:
        await get_cache_client().set(_cache_key(from_date, to_date), json.dumps(data), ttl=_TTL)
    except Exception:
        logger.debug("economic_cache.set.failed", exc_info=True)
