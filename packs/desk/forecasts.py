"""A forecast of a recurring event and the reasoning map kept from it.

After ReFoRM (Lee et al., ICAIF 2026): what helps the next forecast of a
recurring event is the structure of the last one, its factors and the links
between them, checked again against today's evidence. A past answer or
probability reused as it stands does not help, so a map has no field for one.

This module refuses a map whose links name factors it does not define, and a
forecast more confident than its evidence for the size of the move supports.
"""

from __future__ import annotations

import re
from datetime import date
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

TARGET = "target"

#: The most one option may carry, by how well the evidence supports the size
#: of the move, with three or more options and with two.
_CAPS = {"direction_only": (0.50, 0.65), "insufficient": (0.45, 0.55)}


def series_key(series: str) -> str:
    """One spelling per series, so "US CPI m/m" and "us cpi  m/m" are one."""
    return re.sub(r"\s+", " ", series).strip().lower()


class Factor(BaseModel):
    id: str = Field(
        ..., min_length=1, max_length=24, description="Short handle, e.g. 'shelter'."
    )
    name: str = Field(..., min_length=1, max_length=120)
    watch: str = Field(
        ...,
        min_length=1,
        max_length=200,
        description="What to look up next time to read this factor, e.g. 'Zillow rent index, last 3 months'.",
    )


class Link(BaseModel):
    id: str = Field(
        ..., min_length=1, max_length=24, description="Short handle, e.g. 'L1'."
    )
    cause: str = Field(..., description="A factor id.")
    effect: str = Field(
        ..., description="A factor id, or 'target' for the forecast quantity itself."
    )
    relation: Literal["raises", "lowers"]
    mechanism: str = Field(
        ..., min_length=1, max_length=300, description="Why the cause moves the effect."
    )
    holds_when: str = Field(
        ...,
        min_length=1,
        max_length=200,
        description="The condition the link depended on.",
    )
    fails_when: str = Field(
        ..., min_length=1, max_length=200, description="What would break or reverse it."
    )
    source: str = Field(
        ...,
        min_length=1,
        max_length=200,
        description="Where the link was observed: report, date.",
    )


class MapIn(BaseModel):
    event: str = Field(
        ...,
        min_length=1,
        max_length=120,
        description="The event learned from, e.g. 'June 2025 release'.",
    )
    event_date: date = Field(..., description="The day its outcome became known.")
    factors: list[Factor] = Field(..., min_length=1, max_length=12)
    links: list[Link] = Field(..., min_length=1, max_length=16)
    lesson: str | None = Field(
        None,
        max_length=300,
        description="One transferable sentence about how to reason next time, with no figure or outcome in it.",
    )
    reopen: str = Field(
        ...,
        min_length=1,
        max_length=300,
        description="The question to reopen before the next forecast of this series.",
    )

    @model_validator(mode="after")
    def _links_name_known_factors(self) -> MapIn:
        ids = [f.id for f in self.factors]
        if len(set(ids)) != len(ids):
            raise ValueError("factor ids must differ")
        if TARGET in ids:
            raise ValueError("'target' is the forecast quantity, not a factor id")
        link_ids = [link.id for link in self.links]
        if len(set(link_ids)) != len(link_ids):
            raise ValueError("link ids must differ")
        known = set(ids)
        for link in self.links:
            if link.cause not in known:
                raise ValueError(
                    f"link {link.id}: cause '{link.cause}' is not a factor id"
                )
            if link.effect != TARGET and link.effect not in known:
                raise ValueError(
                    f"link {link.id}: effect '{link.effect}' is not a factor id or 'target'"
                )
            if link.cause == link.effect:
                raise ValueError(
                    f"link {link.id}: cause and effect are the same factor"
                )
        if not any(link.effect == TARGET for link in self.links):
            raise ValueError("at least one link must reach 'target'")
        return self


class Option(BaseModel):
    label: str = Field(
        ...,
        min_length=1,
        max_length=80,
        description="e.g. 'Below 0.2%', '0.2% to 0.3%'.",
    )
    probability: float = Field(..., ge=0, le=1)


class LinkCheck(BaseModel):
    link: str = Field(
        ...,
        min_length=1,
        max_length=40,
        description="The link as recalled, e.g. 'M1.L2'.",
    )
    status: Literal["preserved", "reversed", "contradicted", "unverified"]
    evidence: str = Field(
        ...,
        min_length=1,
        max_length=300,
        description="The dated current evidence for that status.",
    )


class ForecastIn(BaseModel):
    series: str = Field(
        ...,
        min_length=1,
        max_length=120,
        description="The recurring event and its metric, spelled as recalled, e.g. 'US CPI m/m'.",
    )
    instrument: str | None = Field(
        None, max_length=32, description="The market it is traded through, if any."
    )
    question: str = Field(
        ...,
        min_length=1,
        max_length=300,
        description="What resolves, with its release and period.",
    )
    options: list[Option] = Field(
        ...,
        min_length=2,
        max_length=6,
        description="Exclusive outcomes that cover every case; probabilities sum to 1.",
    )
    resolves_on: date = Field(..., description="The day the outcome is published.")
    link_checks: list[LinkCheck] = Field(
        default_factory=list,
        max_length=24,
        description="One per recalled link; empty when nothing was recalled.",
    )
    size_support: Literal["direct", "derived", "direction_only", "insufficient"] = (
        Field(
            ...,
            description=(
                "How well current evidence supports the size of the move, apart from its direction: 'direct' a measure "
                "of the target itself, 'derived' computed from components, 'direction_only' the sign but no size, "
                "'insufficient' neither."
            ),
        )
    )
    rationale: str | None = Field(
        None, max_length=600, description="The call in two or three sentences."
    )

    @field_validator("instrument")
    @classmethod
    def _upper(cls, v: str | None) -> str | None:
        return v.strip().upper() if v and v.strip() else None

    @model_validator(mode="after")
    def _probabilities_agree_with_support(self) -> ForecastIn:
        labels = [o.label.strip().lower() for o in self.options]
        if len(set(labels)) != len(labels):
            raise ValueError("option labels must differ")
        total = sum(o.probability for o in self.options)
        if abs(total - 1) > 0.011:
            raise ValueError(f"probabilities sum to {total:.2f}, not 1")
        cap = _CAPS.get(self.size_support)
        if cap is not None:
            limit = cap[0] if len(self.options) >= 3 else cap[1]
            top = max(self.options, key=lambda o: o.probability)
            if top.probability > limit + 1e-9:
                raise ValueError(
                    f"with size_support '{self.size_support}' no option may carry more than {limit:.2f}; "
                    f"'{top.label}' carries {top.probability:.2f}. Spread it, or find evidence for the size"
                )
        return self

    def options_for_storage(self) -> list[dict]:
        total = sum(o.probability for o in self.options)
        return [
            {"label": o.label.strip(), "probability": round(o.probability / total, 4)}
            for o in self.options
        ]


def score(options: list[dict], outcome: str) -> tuple[float, bool] | None:
    """Brier score (mean squared error over the options, 0 best) and whether
    the most likely option was the outcome. None if no option has that label."""
    wanted = outcome.strip().lower()
    labels = [o["label"].strip().lower() for o in options]
    if wanted not in labels:
        return None
    brier = sum(
        (o["probability"] - (1.0 if label == wanted else 0.0)) ** 2
        for o, label in zip(options, labels)
    )
    top = max(options, key=lambda o: o["probability"])
    return round(brier / len(options), 4), top["label"].strip().lower() == wanted


def uniform_brier(n: int) -> float:
    """What saying "no idea" scores on ``n`` options: the bar a forecast must beat."""
    return round((1 - 1 / n) / n, 4)
