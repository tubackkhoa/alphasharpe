"""The prompt tells the agent to launch at once no more subagents than the
sender's plan lets them run: the server reads the number, the harness renders
it, and without a plan the harness's own default stands."""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from src.server.contracts.plan_limits import CountLimit
from src.server.services import plan_limits
from src.server.services.agent_build import build_agent_graph_with_session


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("running", "passed"), [(CountLimit(1, "Free"), 1), (None, None)]
)
async def test_the_build_passes_the_senders_run_cap(running, passed):
    session = MagicMock()
    session.sandbox.vault_secrets = None
    config = MagicMock()
    builder = MagicMock()
    caps = plan_limits.server_caps()
    limits = plan_limits.PlanLimits(
        caps.skills, caps.connectors, caps.custom_subagents, running
    )

    with (
        patch("src.server.services.agent_build.AgentBuilder", return_value=builder),
        patch(
            "src.server.services.agent_build.fetch_user_data_counts",
            new=AsyncMock(return_value=None),
        ),
        patch.object(plan_limits, "limits_for", AsyncMock(return_value=limits)) as read,
    ):
        await build_agent_graph_with_session(
            session=session, config=config, user_id="u-1"
        )

    read.assert_awaited_once_with("u-1")
    assert builder.build.call_args.kwargs["max_concurrent_task_units"] == passed


@pytest.mark.parametrize(
    ("number", "says"),
    [(1, "Launch up to 1 independent"), (None, "Launch up to 3 independent")],
)
def test_the_prompt_says_the_number_it_is_given(number, says):
    from harness.agent.agent import AgentBuilder

    builder = AgentBuilder.__new__(AgentBuilder)
    builder.config = MagicMock()
    builder.config.filesystem.working_directory = "/home/workspace"
    with patch("harness.agent.agent.workspace_path_vars", return_value={}):
        prompt = builder._build_system_prompt(
            "standard", max_concurrent_task_units=number
        )

    assert says in prompt
