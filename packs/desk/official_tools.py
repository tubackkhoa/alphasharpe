"""The central bank watch's tools: read whom the user follows and where each
speaks, and record what was found.

Both stay hidden until the ``central-bank-watch`` skill loads, which carries
how a run goes.
"""

from __future__ import annotations

from datetime import date
from typing import Any

from langchain_core.tools import StructuredTool
from pydantic import BaseModel, Field, ValidationError

from src.packs.desk import official_store as store
from src.packs.desk.officials import ItemIn, Official, Roster, roster
from src.server.pack_api.feed import publish_pack_event

READ = "ReadOfficialWatch"
RECORD = "RecordOfficialItem"
NAMES = (READ, RECORD)

PACK = "desk"
OFFICIALS_CHANGED = "officials_changed"

_VOTE = {
    "yes": "votes",
    "alternate": "alternate",
    "no": "no vote",
    "rotating": "votes in rotation (4 of the largest 5 each month)",
}

_READ_DESCRIPTION = """Read the central bank officials the user follows: each one's role, whether they vote this year, where they publish speeches, the bank's X account, and the addresses already recorded for them.

Returns:
    The followed officials by bank, each with its key, which RecordOfficialItem takes. With none followed, how the user follows them."""

_RECORD_DESCRIPTION = """Record speeches, announcements and X posts found for the officials, so they appear on the user's Desk.

Give each item's own address, not a listing page. An address already recorded is skipped, so a run that meets the same page twice adds nothing.

Returns:
    What was recorded and what was already there."""


class ReadArgs(BaseModel):
    bank: str | None = Field(
        None, description="Only this bank's officials: 'fed', 'boe', 'ecb' or 'boj'."
    )


class RecordArgs(BaseModel):
    items: list[ItemIn] = Field(..., min_length=1, max_length=25)


def _refusal(e: ValidationError) -> str:
    problems = "; ".join(
        f"{'.'.join(str(p) for p in err['loc'])}: {err['msg'].removeprefix('Value error, ')}"
        for err in e.errors()[:5]
    )
    return f"Not recorded, fix and call again: {problems}"


def _official_line(o: Official, year: int, seen: list[str]) -> str:
    vote = o.vote_in(year)
    where = (
        f"Speeches: {o.speeches}"
        if o.speeches
        else f"No speeches page of their own; start at {o.site}"
    )
    lines = [
        f"- {o.key} · {o.name}, {o.role}, {_VOTE[vote] if vote else 'vote not in the roster'}. {where}"
    ]
    if seen:
        lines.append(f"  Already recorded: {', '.join(seen)}")
    return "\n".join(lines)


def render_watch(
    r: Roster, followed: list[Official], seen: dict[str, list[str]], today: date
) -> str:
    if not followed:
        return (
            "The user follows no central bank officials. They follow officials or whole banks on the "
            "Desk's Central banks tab; tell them so, or ask whom to watch."
        )
    year = today.year
    parts = [
        f"Following {len(followed)} officials. Roster compiled {r.compiled} from each bank's own pages; "
        f"votes are for {year}."
    ]
    if any(o.vote_in(year) is None for o in followed):
        parts.append(
            f"The roster does not cover {year}'s votes: say the voter marks may be out of date."
        )
    for bank in r.banks:
        mine = [o for o in followed if o.bank == bank.key]
        if not mine:
            continue
        head = f"{bank.name} ({bank.key}). X: @{bank.x}, the bank's own account. All speeches: {bank.speeches}"
        if bank.key in seen:
            head += f"\n  Already recorded for the bank: {', '.join(seen[bank.key])}"
        parts.append(
            "\n".join(
                [head, *(_official_line(o, year, seen.get(o.key, [])) for o in mine)]
            )
        )
    return "\n\n".join(parts)


def make_official_tools(
    user_id: str, workspace_id: str | None, thread_id: str | None
) -> tuple[Any, ...]:
    async def read(bank: str | None = None) -> str:
        r = roster()
        followed = r.followed(await store.follows(user_id))
        if bank:
            followed = [o for o in followed if o.bank == bank.strip().lower()]
        keys = [o.key for o in followed] + sorted({o.bank for o in followed})
        seen = await store.recent_urls(user_id, keys)
        return render_watch(r, followed, seen, date.today())

    async def record(**fields: Any) -> str:
        try:
            items = RecordArgs(**fields).items
        except ValidationError as e:
            return _refusal(e)
        added = await store.record_items(
            user_id, items, workspace_id=workspace_id, thread_id=thread_id
        )
        new = [i for i, a in zip(items, added) if a]
        old = [i for i, a in zip(items, added) if not a]
        if new:
            await publish_pack_event(
                user_id, PACK, OFFICIALS_CHANGED, change="recorded"
            )
        parts = []
        if new:
            parts.append(
                f"Recorded {len(new)}: "
                + "; ".join(f'{i.who} {i.kind} "{i.title}"' for i in new)
            )
        if old:
            parts.append(
                f"Already recorded, skipped {len(old)}: "
                + "; ".join(i.url for i in old)
            )
        return ". ".join(parts) + "."

    return (
        StructuredTool.from_function(
            coroutine=read,
            name=READ,
            description=_READ_DESCRIPTION,
            args_schema=ReadArgs,
        ),
        StructuredTool.from_function(
            coroutine=record,
            name=RECORD,
            description=_RECORD_DESCRIPTION,
            args_schema=RecordArgs,
            handle_validation_error=_refusal,
        ),
    )
