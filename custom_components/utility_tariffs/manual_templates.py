"""Starting shapes for a tariff typed in by the household.

A template only fills the form: the name of the main rate and the name and hours of one timed
rate. The household types the prices. The result is the same saved rates as a tariff typed from
nothing, and goes through the same compile step and checks.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class TimedShape:
    """A timed rate: its name and the hours it applies each day."""

    name: str
    start: str
    end: str


@dataclass(frozen=True)
class Template:
    """The name of the main rate, and the timed rate the shape adds, if any."""

    base_name: str
    timed: TimedShape | None = None


BLANK = "blank"
DEFAULT_BASE_NAME = "Day"

TEMPLATES: dict[str, Template] = {
    "flat": Template("All day"),
    "day_night": Template("Day", TimedShape("Night", "23:00:00", "08:00:00")),
    "peak_offpeak": Template("Off-peak", TimedShape("Peak", "17:00:00", "19:00:00")),
    "cheap_midday": Template("Day", TimedShape("Midday", "11:00:00", "15:00:00")),
    "cheap_overnight": Template("Day", TimedShape("Overnight", "02:00:00", "06:00:00")),
    BLANK: Template(DEFAULT_BASE_NAME),
}


def typed_shape(typed: dict[str, Any]) -> dict[str, Any]:
    """Take the timed rate's price and hours out of the *typed* form. Empty when it asked none."""
    keys = {"timed_rate": "rate", "timed_start": "start", "timed_end": "end"}
    return {saved: typed.pop(key) for key, saved in keys.items() if key in typed}


def timed_period(template: Template, typed: dict[str, Any]) -> dict[str, Any]:
    """The saved timed rate of *template*, at the price and hours typed over its own."""
    shape = template.timed
    assert shape is not None  # nosec B101 - only a shape with a timed rate asks for one
    return {"name": shape.name, "start": shape.start, "end": shape.end, **typed}
