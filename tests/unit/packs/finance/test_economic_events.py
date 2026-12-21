"""The economic-calendar classifier (src/packs/finance/economic_events.py).

The rows follow the country codes and event names of FMP's economic-calendar
endpoint. They were written from its naming, not captured from a live read:
replace them with a saved live read once one is taken (SPEC-001, task 1).
"""

import pytest

from src.packs.finance.economic_events import CATEGORIES, classify, parse_categories

CLASSIFIED = [
    ("US", "Fed Interest Rate Decision", "fomc"),
    ("US", "Federal Funds Rate", "fomc"),
    ("GB", "BoE Interest Rate Decision", "boe"),
    ("UK", "Bank of England Interest Rate Decision", "boe"),
    ("EU", "ECB Interest Rate Decision", "ecb"),
    ("EU", "Deposit Facility Rate", "ecb"),
    ("EA", "Main Refinancing Rate", "ecb"),
    ("JP", "BoJ Interest Rate Decision", "boj"),
    ("US", "Inflation Rate YoY", "cpi"),
    ("US", "Core Inflation Rate MoM", "cpi"),
    ("US", "CPI", "cpi"),
    ("GB", "Inflation Rate YoY", "cpi"),
    ("EU", "Inflation Rate YoY Flash", "cpi"),
    ("EU", "HICP Final", "cpi"),
    ("JP", "Core Inflation Rate YoY", "cpi"),
    ("US", "PCE Price Index YoY", "pce"),
    ("US", "Core PCE Price Index MoM", "pce"),
    ("US", "Non Farm Payrolls", "nfp"),
    ("US", "Nonfarm Payrolls Private", "nfp"),
    ("US", "ADP Employment Change", "adp"),
    ("US", "ADP Employment Change Weekly", "adp"),
]

UNCLASSIFIED = [
    ("JP", "Tokyo CPI YoY"),                      # regional print
    ("DE", "Inflation Rate YoY Prel"),            # not one of the four economies
    ("DE", "CPI Bavaria MoM"),
    ("US", "Michigan Inflation Expectations"),    # a survey, not the print
    ("US", "Fed Chair Powell Speech"),            # not the decision
    ("US", "FOMC Minutes"),
    ("CA", "BoC Interest Rate Decision"),         # another bank
    ("US", "3-Month Bill Auction"),
    ("US", "PPI MoM"),
    ("GB", "Non Farm Payrolls"),                  # wrong country for the rule
    ("", "Inflation Rate YoY"),
    ("US", ""),
]


@pytest.mark.parametrize("country,event,expected", CLASSIFIED)
def test_classifies_the_eight_event_types(country, event, expected):
    assert classify(country, event) == expected


@pytest.mark.parametrize("country,event", UNCLASSIFIED)
def test_leaves_other_rows_unclassified(country, event):
    assert classify(country, event) is None


def test_country_code_case_and_spacing_do_not_matter():
    assert classify(" us ", "non farm payrolls") == "nfp"


def test_every_category_is_reached():
    assert {c for _, _, c in CLASSIFIED} == set(CATEGORIES)


def test_parse_categories():
    assert parse_categories(None) is None
    assert parse_categories("  ") is None
    assert parse_categories("FOMC, cpi,") == {"fomc", "cpi"}
    with pytest.raises(ValueError, match="gdp"):
        parse_categories("cpi,gdp")
