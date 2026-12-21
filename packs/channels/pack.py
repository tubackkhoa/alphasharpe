"""What the channels pack adds: the gateway's routes, its tables, and the
sweeper that takes up inbound updates a stopped worker left."""

from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import AsyncIterator

from src.packs import HttpPart, Pack, ServerPart

logger = logging.getLogger(__name__)

#: How often each worker looks for updates no worker is handling.
SWEEP_SECONDS = 60


def _http() -> HttpPart:
    from src.packs.channels.routes import router

    return HttpPart(routers=(router,))


@contextlib.asynccontextmanager
async def _sweeper() -> AsyncIterator[None]:
    from src.packs.channels import inbound, store

    async def loop() -> None:
        while True:
            try:
                await inbound.sweep()
                await store.prune()
            except Exception:
                logger.warning("[channels] sweep failed", exc_info=True)
            await asyncio.sleep(SWEEP_SECONDS)

    task = asyncio.create_task(loop())
    try:
        yield
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        await inbound.stop_all()
        from src.packs.channels.apps.telegram import TELEGRAM
        from src.packs.channels.apps.whatsapp import WHATSAPP

        await TELEGRAM.close()
        await WHATSAPP.close()


async def _stop_inbound() -> None:
    from src.packs.channels import inbound

    await inbound.stop_all()


PACK = Pack(
    name="channels",
    server=ServerPart(
        http=_http,
        services=(_sweeper,),
        # An inbound message starts a turn; a draining server stops taking them.
        turn_starters=(("channels inbound", _stop_inbound),),
        tables=(
            "channel_bots",
            "channel_identities",
            "channel_link_codes",
            "channel_settings",
            "channel_updates",
            "channel_sends",
            "channel_automation_runs",
            "channel_held",
        ),
    ),
)
