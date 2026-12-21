"""What the desk pack adds to an agent: TrackPlan and its routing line,
forecast memory behind the ``event-forecast`` skill, and the central bank
watch behind ``central-bank-watch``."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any

from harness.agent.parts import AgentPart, PlacedSkill, PromptBuild, ToolBuild, ToolSet

_PROMPTS = Path(__file__).parent / "prompts"


def _tool_sets(build: ToolBuild) -> tuple[ToolSet, ...]:
    # A plan is the sender's own: a shared workspace's turn records none.
    if build.user_id is None or not build.own_data:
        return ()
    from src.packs.desk import forecast_tools, official_tools
    from src.packs.desk.tools import TRACK, make_track_plan

    workspace_id = build.workspace_id or None
    tool = make_track_plan(build.user_id, workspace_id, build.thread_id)
    memory = forecast_tools.make_forecast_tools(
        build.user_id, workspace_id, build.thread_id
    )
    watch = official_tools.make_official_tools(
        build.user_id, workspace_id, build.thread_id
    )
    return (
        ToolSet(
            name="desk",
            tools=(tool, *memory, *watch),
            free_of_computer=(TRACK, *forecast_tools.NAMES, *official_tools.NAMES),
        ),
    )


def _skills() -> tuple[PlacedSkill, ...]:
    from harness.agent.parts import SkillDefinition
    from src.packs.desk import official_tools
    from src.packs.desk.forecast_tools import NAMES

    return (
        PlacedSkill(
            SkillDefinition(
                name="event-forecast",
                # Keep in sync with the `description:` in
                # plugins/desk_forecasting/skills/event-forecast/SKILL.md
                # frontmatter: this one drives the agent's discovery, that
                # one the sandbox skill manifest.
                description=(
                    "Forecasting a recurring event with memory of the last ones: a "
                    "data release (CPI, payrolls, inventories), an earnings print, a "
                    "rate decision. Rechecks the reasoning kept from earlier events "
                    "against today's evidence, records a probability forecast, and "
                    "after the outcome scores it and keeps what it taught. Triggers on "
                    "what will X print, odds of a beat or a hike, event preview with "
                    "probabilities, a trade plan built around a scheduled release, "
                    "post-release review. Unlocks RecallEventMemory, RecordForecast, "
                    "RecordOutcome."
                ),
                # Hidden until the skill loads: the order they are used in is
                # the skill's, and no other turn pays for their schemas.
                tool_names=NAMES,
                skill_md_path="skills/event-forecast/SKILL.md",
                command="event-forecast",
            ),
            after=None,
            # Only the main agent binds the tools.
            subagents=False,
        ),
        PlacedSkill(
            SkillDefinition(
                name="central-bank-watch",
                # Keep in sync with the `description:` in
                # plugins/central_bank_watch/skills/central-bank-watch/SKILL.md.
                description=(
                    "Checking what the central bank officials the user follows (Fed, "
                    "BoE, ECB, BoJ) have said lately: speeches, announcements and X "
                    "posts, recorded to the user's Desk without repeats. Triggers on "
                    "what did Fed / ECB speakers say, central bank watch, Fedspeak "
                    "round-up, check my followed officials, a recurring check of them. "
                    "Unlocks ReadOfficialWatch, RecordOfficialItem."
                ),
                tool_names=official_tools.NAMES,
                skill_md_path="skills/central-bank-watch/SKILL.md",
                command="central-bank-watch",
            ),
            after=None,
            subagents=False,
        ),
    )


def _bundles() -> tuple[str, ...]:
    """The event-forecast and central-bank-watch skills."""
    return ("desk-forecasting", "central-bank-watch")


def _prompt_defaults() -> Mapping[str, Any]:
    return {"desk_enabled": True}


def _prompt_vars(build: PromptBuild) -> Mapping[str, Any]:
    return {"desk_enabled": build.main_agent or "desk" in build.tool_sets}


def _prompt_templates() -> Path:
    return _PROMPTS


def _prompt_sources() -> Iterable[Path]:
    return (*_PROMPTS.rglob("*.j2"), Path(__file__))


AGENT = AgentPart(
    name="desk",
    tool_sets=_tool_sets,
    prompt_defaults=_prompt_defaults,
    prompt_vars=_prompt_vars,
    prompt_templates=_prompt_templates,
    prompt_sources=_prompt_sources,
    skills=_skills,
    bundles=_bundles,
)
