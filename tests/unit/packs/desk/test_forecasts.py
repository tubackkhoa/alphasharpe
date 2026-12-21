"""Forecast memory keeps structure and never an answer: a map's links name
its own factors, a forecast is no more confident than its evidence for size
allows, and a score is the mean squared error over the options."""

from __future__ import annotations

import re
from datetime import date
from pathlib import Path

import pytest
from pydantic import ValidationError

from src.packs.desk.forecasts import ForecastIn, MapIn, score, series_key, uniform_brier

pytestmark = pytest.mark.pack("desk")

MAP = dict(
    event="June release",
    event_date="2026-07-14",
    factors=[
        dict(id="shelter", name="Shelter", watch="rent indices"),
        dict(id="energy", name="Gasoline", watch="monthly average"),
    ],
    links=[
        dict(
            id="L1",
            cause="shelter",
            effect="target",
            relation="raises",
            mechanism="m",
            holds_when="h",
            fails_when="f",
            source="s",
        ),
        dict(
            id="L2",
            cause="energy",
            effect="shelter",
            relation="lowers",
            mechanism="m",
            holds_when="h",
            fails_when="f",
            source="s",
        ),
    ],
    reopen="Is shelter still lagging rents?",
)
FORECAST = dict(
    series="US CPI m/m",
    question="June CPI",
    resolves_on="2026-07-14",
    size_support="derived",
    options=[
        dict(label="Low", probability=0.2),
        dict(label="Mid", probability=0.6),
        dict(label="High", probability=0.2),
    ],
)


def _links(**change):
    return {**MAP, "links": [{**MAP["links"][0], **change}]}


def test_one_spelling_per_series():
    assert series_key("  US  CPI m/m ") == series_key("us cpi M/M")


def test_a_map_holds_no_field_for_an_outcome():
    assert not {"outcome", "probability", "actual", "brier"} & set(MapIn.model_fields)
    assert MapIn(**MAP).links[1].effect == "shelter"


@pytest.mark.parametrize(
    ("bad", "why"),
    [
        (_links(cause="wages"), "cause 'wages' is not a factor id"),
        (_links(effect="wages"), "effect 'wages' is not a factor id or 'target'"),
        (_links(effect="shelter"), "cause and effect are the same factor"),
        ({**MAP, "links": [MAP["links"][1]]}, "at least one link must reach 'target'"),
        (
            {**MAP, "factors": [MAP["factors"][0], MAP["factors"][0]]},
            "factor ids must differ",
        ),
    ],
)
def test_a_map_is_refused_when_its_links_do_not_fit_its_factors(bad, why):
    with pytest.raises(ValidationError, match=re.escape(why)):
        MapIn(**bad)


def test_a_forecast_is_no_more_confident_than_its_evidence_for_size():
    assert ForecastIn(**FORECAST).options_for_storage()[1] == {
        "label": "Mid",
        "probability": 0.6,
    }
    with pytest.raises(ValidationError, match="no option may carry more than 0.50"):
        ForecastIn(**{**FORECAST, "size_support": "direction_only"})
    with pytest.raises(ValidationError, match="no option may carry more than 0.45"):
        ForecastIn(
            **{
                **FORECAST,
                "size_support": "insufficient",
                "options": [
                    dict(label="a", probability=0.5),
                    dict(label="b", probability=0.3),
                    dict(label="c", probability=0.2),
                ],
            }
        )
    # Two options cannot both sit under a half, so the bar is higher there.
    two = [dict(label="Hold", probability=0.6), dict(label="Cut", probability=0.4)]
    assert ForecastIn(**{**FORECAST, "size_support": "direction_only", "options": two})
    with pytest.raises(ValidationError, match="more than 0.55"):
        ForecastIn(**{**FORECAST, "size_support": "insufficient", "options": two})


def test_probabilities_sum_to_one_and_labels_differ():
    with pytest.raises(ValidationError, match="sum to 0.90"):
        ForecastIn(
            **{
                **FORECAST,
                "options": [
                    dict(label="a", probability=0.5),
                    dict(label="b", probability=0.4),
                ],
            }
        )
    with pytest.raises(ValidationError, match="labels must differ"):
        ForecastIn(
            **{
                **FORECAST,
                "options": [
                    dict(label="a", probability=0.5),
                    dict(label="A ", probability=0.5),
                ],
            }
        )


def test_the_score_is_the_mean_squared_error_over_the_options():
    options = ForecastIn(**FORECAST).options_for_storage()
    assert score(options, " mid ") == (0.08, True)
    assert score(options, "High") == (0.3467, False)
    assert score(options, "Higher") is None
    assert uniform_brier(3) == 0.2222 and uniform_brier(2) == 0.25


def test_recall_shows_structure_and_no_past_answer():
    from src.packs.desk.forecast_tools import _render_recall

    row = {**MapIn(**MAP).model_dump(), "event_date": date(2026, 7, 14)}
    pending = [
        {
            "forecast_id": "afc29e94-0000",
            "question": "July CPI",
            "resolves_on": date(2026, 8, 12),
            "options": [{"label": "Mid", "probability": 0.6}],
        }
    ]
    text = _render_recall(
        "US CPI m/m",
        {"maps": [row], "pending": pending, "known": []},
        date(2026, 8, 13),
    )
    assert (
        "M1.L1: shelter raises target." in text
        and "Reopen: Is shelter still lagging rents?" in text
    )
    assert "outcome due" in text and "afc29e94" in text
    assert "0.6" not in text and "60%" not in text
    assert "Series with memory: A; B" in _render_recall(
        "X", {"maps": [], "pending": [], "known": ["A", "B"]}, date.today()
    )


def test_the_skill_reads_the_same_in_the_registry_and_its_file():
    from src.packs.desk.agent import _skills
    from src.packs.desk.forecast_tools import NAMES

    placed = next(p for p in _skills() if p.skill.name == "event-forecast")
    text = (
        Path(__file__).parents[4]
        / "packs/desk/plugins/desk_forecasting/skills/event-forecast/SKILL.md"
    ).read_text()
    frontmatter = re.search(r'^description: "(.*)"$', text, re.M).group(1)
    assert placed.skill.description == frontmatter
    assert placed.skill.tool_names == NAMES
    assert all(name in text for name in NAMES)
