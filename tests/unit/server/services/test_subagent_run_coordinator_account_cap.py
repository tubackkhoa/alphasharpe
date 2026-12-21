"""A run a turn launches is admitted only while its account runs fewer
subagents than its plan lets it run at once."""

from unittest.mock import AsyncMock

import pytest

from harness.agent.middleware.background_subagent.registry import TaskRunRejected
from src.server.contracts.plan_limits import CountLimit
from src.server.database.runs import subagent_runs as sr_db
from src.server.services import plan_limits
from src.server.services.subagent_run_coordinator import SubagentRunCoordinator

COORD_SRDB = "src.server.services.subagent_run_coordinator.sr_db"


def _plan(monkeypatch, running: CountLimit | None, *, plans: bool = True):
    caps = plan_limits.server_caps()
    monkeypatch.setattr(plan_limits, "plans_limit", lambda: plans)
    monkeypatch.setattr(
        plan_limits,
        "limits_for",
        AsyncMock(
            return_value=plan_limits.PlanLimits(
                caps.skills, caps.connectors, caps.custom_subagents, running
            )
        ),
    )
    account = AsyncMock(return_value="u-1")
    monkeypatch.setattr(f"{COORD_SRDB}.run_account", account)
    return account


@pytest.mark.asyncio
async def test_a_run_past_the_plans_cap_is_refused_naming_the_plan(monkeypatch):
    _plan(monkeypatch, CountLimit(1, "Free"))
    start = AsyncMock(side_effect=sr_db.SubagentRunCapError(1))
    monkeypatch.setattr(f"{COORD_SRDB}.start_task_run", start)

    with pytest.raises(TaskRunRejected) as refused:
        await SubagentRunCoordinator("t-1").start_task_run(
            task_id="k1", cause="init", parent_run_id="r-1", spending_run_id="r-1"
        )

    assert refused.value.reason == (
        "you can run 1 subagent at once (your Free plan's limit), and that many are running now. "
        "Wait for one of them to finish, then launch this one again"
    )
    # It lifts once one of the account's runs ends.
    assert (refused.value.busy, refused.value.final) == (True, False)
    assert start.await_args.kwargs["account_cap"] == ("u-1", 1)


@pytest.mark.asyncio
async def test_a_run_under_the_cap_starts_with_it(monkeypatch):
    account = _plan(monkeypatch, CountLimit(3, "Retail"))
    start = AsyncMock(return_value={"task_run_id": "run-1"})
    monkeypatch.setattr(f"{COORD_SRDB}.start_task_run", start)
    monkeypatch.setattr(SubagentRunCoordinator, "_append_v2_frame", AsyncMock())
    monkeypatch.setattr(
        "src.server.services.thread_control_stream.announce_task_run_started",
        AsyncMock(),
    )
    # A resume counts as a launch does.
    monkeypatch.setattr(
        SubagentRunCoordinator, "get_latest_run", AsyncMock(return_value=None)
    )

    await SubagentRunCoordinator("t-1").start_task_run(
        task_id="k1", cause="resume", parent_run_id="r-2", spending_run_id="r-2"
    )

    assert start.await_args.kwargs["account_cap"] == ("u-1", 3)
    account.assert_awaited_once_with("t-1", "r-2")


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("kwargs", "plans", "running"),
    [
        (
            {"subagent_type": "workflow", "parent_run_id": "r-1"},
            True,
            CountLimit(1, "Free"),
        ),
        ({"parent_run_id": None}, True, CountLimit(1, "Free")),  # a workflow's child
        ({"parent_run_id": "r-1"}, False, CountLimit(1, "Free")),  # no plans here
        ({"parent_run_id": "r-1"}, True, None),  # no plan on record
    ],
)
async def test_no_cap_where_no_plan_sets_one_or_for_a_workflows_runs(
    monkeypatch, kwargs, plans, running
):
    account = _plan(monkeypatch, running, plans=plans)
    start = AsyncMock(return_value={"task_run_id": "run-1"})
    monkeypatch.setattr(f"{COORD_SRDB}.start_task_run", start)
    monkeypatch.setattr(SubagentRunCoordinator, "_append_v2_frame", AsyncMock())
    monkeypatch.setattr(
        "src.server.services.thread_control_stream.announce_task_run_started",
        AsyncMock(),
    )

    await SubagentRunCoordinator("t-1").start_task_run(
        task_id="k1", cause="init", **kwargs
    )

    assert start.await_args.kwargs["account_cap"] is None
    if (
        not plans
        or kwargs.get("subagent_type") == "workflow"
        or not kwargs.get("parent_run_id")
    ):
        account.assert_not_awaited()
