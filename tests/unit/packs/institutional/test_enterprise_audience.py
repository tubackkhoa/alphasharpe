"""The institutional connectors on the enterprise plan only: the setting the
README gives, read with the accounts pack's ``accounts_plan`` source.

A user on another plan goes without all three servers, in the built-in list
and in their resolved set, and without the skills their bundles ship; the
relay judges their calls the same way; and a plan change is the next answer.
"""

from __future__ import annotations

import re
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest
import yaml

from harness.config.core import MCPConfig
from harness.config.utils import create_mcp_config
from src.packs.accounts import audience, store
from src.server.pack_api.relay import admits
from src.server.services import mcp_audience
from src.server.services.plugins.bundled import component_owners
from tests.unit.server.services.test_resolve_mcp_config import _resolve

pytestmark = pytest.mark.pack("accounts", "institutional")

INSTITUTIONAL = {"gs_marquee", "jpm_dataquery", "bloomberg"}
SKILLS = {"goldman-marquee", "jpm-dataquery"}
README = Path(__file__).parents[4] / "packs" / "institutional" / "README.md"


def _readme_setting() -> list[dict]:
    """The servers of the YAML block under "Enterprise plan only"."""
    section = README.read_text(encoding="utf-8").split("## Enterprise plan only", 1)[1]
    block = re.search(r"```yaml\n(.*?)```", section, re.S).group(1)
    return yaml.safe_load(block)["mcp"]["servers"]


@pytest.fixture
def deployment(monkeypatch):
    """The pack's servers with the README's setting laid over them, every
    credential set so none is left out, and ``account_plans`` as a dict."""
    monkeypatch.setenv("GS_MARQUEE_CLIENT_ID", "id")
    monkeypatch.setenv("GS_MARQUEE_CLIENT_SECRET", "secret")
    monkeypatch.setenv("BLOOMBERG_MCP_URL", "https://bridge.example.test/mcp")
    monkeypatch.setenv("BLOOMBERG_MCP_TOKEN", "x" * 32)
    monkeypatch.setenv("JPM_DATAQUERY_CLIENT_ID", "jpm-id")
    monkeypatch.setenv("JPM_DATAQUERY_CLIENT_SECRET", "jpm-secret")
    config = create_mcp_config(
        {"tool_discovery_enabled": True, "servers": _readme_setting()}
    )
    servers = [s for s in config.servers if s.name in INSTITUTIONAL]
    assert {s.name for s in servers} == INSTITUTIONAL

    rows = {
        "user-enterprise": "enterprise",
        "user-retail": "retail",
        "user-free": "free",
    }

    async def plan_of(user_id):
        return rows.get(user_id)

    monkeypatch.setattr(store, "plan_of", plan_of)
    from src.server import runtime

    monkeypatch.setattr(
        runtime, "agent_config", SimpleNamespace(mcp=MCPConfig(servers=servers))
    )
    with (
        patch(
            "src.server.services.egress.builtin_parts.audience_sources",
            return_value={audience.WORD: audience.PLAN},
        ),
        patch("src.server.services.mcp_audience._memo", return_value=None),
        patch(
            "src.server.services.plugins.bundled.enforcement_owners",
            side_effect=component_owners,
        ),
    ):
        yield SimpleNamespace(servers=servers, rows=rows)


def test_the_readme_setting_names_every_server_and_the_plan(deployment):
    for server in deployment.servers:
        assert server.audience.roles == ["enterprise"]
        assert server.audience.role_source == "accounts_plan"
    marquee = next(s for s in deployment.servers if s.name == "gs_marquee")
    # Marquee runs on the computer, with no relay to hold the audience.
    assert marquee.transport == "stdio"


@pytest.mark.asyncio
@pytest.mark.parametrize("user_id", ["user-free", "user-retail", "user-nobody"])
async def test_another_plan_goes_without_all_three_and_their_skills(
    deployment, user_id
):
    assert (await mcp_audience.withheld_for(user_id)).names == INSTITUTIONAL
    assert SKILLS <= await mcp_audience.withheld_skills(user_id)
    for server in deployment.servers:
        assert await admits(server, user_id) is False

    resolved = await _resolve(
        SimpleNamespace(mcp=MCPConfig(servers=deployment.servers)), [], user_id=user_id
    )
    assert {s.name for s in resolved.servers} & INSTITUTIONAL == set()
    assert resolved.withheld_builtin_names == INSTITUTIONAL


@pytest.mark.asyncio
async def test_enterprise_gets_them(deployment):
    assert (await mcp_audience.withheld_for("user-enterprise")).names == frozenset()
    assert SKILLS & await mcp_audience.withheld_skills("user-enterprise") == set()

    resolved = await _resolve(
        SimpleNamespace(mcp=MCPConfig(servers=deployment.servers)),
        [],
        user_id="user-enterprise",
    )
    assert {s.name for s in resolved.servers} == INSTITUTIONAL


@pytest.mark.asyncio
async def test_a_plan_change_is_the_next_answer(deployment):
    bloomberg = next(s for s in deployment.servers if s.name == "bloomberg")

    assert await admits(bloomberg, "user-free") is False
    deployment.rows["user-free"] = "enterprise"
    assert await admits(bloomberg, "user-free") is True
    deployment.rows["user-free"] = "free"
    assert await admits(bloomberg, "user-free") is False
