"""The published schedule (src/packs/finance/economic_schedule.py and its JSON):
every row is a classified event a calendar can show, at the right UTC time."""

import json
from pathlib import Path

from src.packs.finance.economic_events import CATEGORIES, classify
from src.packs.finance.economic_schedule import scheduled

FILE = Path("src/packs/finance/economic_schedule.json")


def test_every_series_is_well_formed():
    data = json.loads(FILE.read_text())
    assert data["compiled"]
    for series in data["series"]:
        assert series["category"] in CATEGORIES
        assert series["source"].startswith("https://")
        assert series["dates"] == sorted(series["dates"]), series["event"]
        assert len(set(series["dates"])) == len(series["dates"]), series["event"]


def test_each_row_classifies_as_its_own_category():
    """The classifier and the schedule agree, so FMP's row for an event
    replaces the schedule's on the same day."""
    for row in scheduled("2000-01-01", "2100-01-01"):
        if row["event"] == "FOMC Monetary Policy Strategy Meeting":
            continue  # not a rate decision, so FMP would not carry it as one
        assert classify(row["country"], row["event"]) == row["category"], row["event"]


def test_stated_times_convert_to_utc_across_daylight_saving():
    rows = {(r["category"], r["date"][:10]): r for r in scheduled("2027-01-01", "2027-12-31")}
    # 2:00 p.m. New York: EST in January, EDT from 14 March 2027.
    assert rows[("fomc", "2027-01-27")]["date"] == "2027-01-27 19:00:00"
    assert rows[("fomc", "2027-03-17")]["date"] == "2027-03-17 18:00:00"
    assert rows[("nfp", "2027-01-08")]["date"] == "2027-01-08 13:30:00"
    assert rows[("nfp", "2027-01-08")]["time_tba"] is False


def test_unstated_times_are_marked_and_kept_on_their_day():
    row = next(r for r in scheduled("2026-12-17", "2026-12-17") if r["category"] == "boe")
    assert row["time_tba"] is True
    assert row["date"] == "2026-12-17 12:00:00"


def test_rows_carry_no_values_and_say_where_they_came_from():
    rows = scheduled("2026-12-01", "2027-01-31")
    assert rows
    assert all(r["source"] == "schedule" and r["actual"] is None and r["estimate"] is None for r in rows)
    assert [r["date"] for r in rows] == sorted(r["date"] for r in rows)


def test_range_keeps_both_ends():
    days = {r["date"][:10] for r in scheduled("2026-12-17", "2026-12-18")}
    assert days == {"2026-12-17", "2026-12-18"}
