"""An account's plan cap on subagent runs at once, against real Postgres.

The runs a turn launched count across every thread of the account, a finished
one frees its slot, a workflow's runs are not counted, and two admissions for
one account count one at a time, which only a real database can show.
"""

from __future__ import annotations

import asyncio
import uuid

import pytest

from src.server.database.computer import create_computer
from src.server.database.conversation import create_thread
from src.server.database.runs import subagent_runs
from src.server.database.runs.lifecycle import start_run
from src.server.database.workspace import create_workspace_on_computer

pytestmark = [pytest.mark.integration, pytest.mark.asyncio(loop_scope="session")]


async def _turns(user_id: str, *names: str) -> list[tuple[str, str]]:
    """A thread with a turn in progress on a workspace of its own for each
    name: ``(thread_id, run_id)``."""
    computer = await create_computer(
        user_id,
        kind="daytona",
        name=f"box {uuid.uuid4().hex[:8]}",
        status="running",
        provider_ref=f"sb-{uuid.uuid4().hex[:8]}",
    )
    turns = []
    for name in names:
        workspace = await create_workspace_on_computer(
            user_id, computer_id=str(computer["computer_id"]), name=name
        )
        thread_id = str(uuid.uuid4())
        await create_thread(
            conversation_thread_id=thread_id,
            workspace_id=str(workspace["workspace_id"]),
            current_status="in_progress",
            msg_type="agent",
        )
        run_id = str(uuid.uuid4())
        await start_run(
            run_id=run_id,
            thread_id=thread_id,
            request_key=str(uuid.uuid4()),
            turn_index=1,
            metadata={"msg_type": "agent", "user_id": user_id},
        )
        turns.append((thread_id, run_id))
    return turns


async def _task(
    turn: tuple[str, str] | None,
    thread_id: str,
    task_id: str,
    cap: tuple[str, int] | None,
    *,
    subagent_type: str = "research",
    conn=None,
) -> dict:
    """A run of ``task_id`` the turn launched; ``turn`` None for one no turn
    launched (a workflow's child)."""
    return await subagent_runs.start_task_run(
        task_run_id=str(uuid.uuid4()),
        thread_id=thread_id,
        task_id=task_id,
        cause="init",
        subagent_type=subagent_type,
        parent_run_id=turn[1] if turn else None,
        launch_tool_call_id=f"call-{task_id}" if turn else None,
        spending_run_id=turn[1] if turn else None,
        account_cap=cap,
        conn=conn,
    )


async def test_an_account_runs_as_many_at_once_as_its_plan_lets_it(seed_user):
    user = seed_user["user_id"]
    research, macro = await _turns(user, "Research", "Macro")
    assert await subagent_runs.run_account(research[0], research[1]) == user
    cap = (user, 2)

    first = await _task(research, research[0], "k1", cap)
    await _task(macro, macro[0], "k2", cap)
    with pytest.raises(subagent_runs.SubagentRunCapError) as refused:
        await _task(research, research[0], "k3", cap)
    assert refused.value.cap == 2

    # A finished run frees its slot.
    await subagent_runs.finalize_task_run(
        task_run_id=str(first["task_run_id"]), status="completed"
    )
    await _task(research, research[0], "k3", cap)


async def test_a_workflows_runs_are_not_counted(seed_user):
    user = seed_user["user_id"]
    (turn,) = await _turns(user, "Research")
    cap = (user, 1)

    await _task(turn, turn[0], "w1", None, subagent_type="workflow")
    await _task(None, turn[0], "w1-child", None)
    await _task(turn, turn[0], "k1", cap)
    with pytest.raises(subagent_runs.SubagentRunCapError):
        await _task(turn, turn[0], "k2", cap)


async def test_an_admission_waits_for_one_of_the_same_account_and_counts_its_run(
    seed_user, test_db_pool
):
    """With room for one more, the second of two admissions on another of the
    account's threads waits for the first to commit, then is refused."""
    user = seed_user["user_id"]
    a, b = await _turns(user, "A", "B")
    cap = (user, 1)

    async with test_db_pool.connection() as first, test_db_pool.connection() as second:
        async with first.transaction():
            await _task(a, a[0], "k1", cap, conn=first)
            racing = asyncio.create_task(_task(b, b[0], "k2", cap, conn=second))
            await asyncio.sleep(0.5)
            assert not racing.done()
        with pytest.raises(subagent_runs.SubagentRunCapError):
            await racing
