"""The energy in a cubic metre of gas, for a meter that counts volume, and how it changes by date.

A bill gives it as a heating value (MJ in a cubic metre) and a pressure or correction factor. Both
move a little from bill to bill, and a bill only says what they were once it is over. So each
figure has the day it starts, which may be past, and the use since that day is counted again.

The options hold every figure in `gas_figures`, oldest first. `kwh_per_m3` is always the newest one,
so a version from before the dates still reads the meter.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from math import isclose
from typing import Any

from utility_tariffs_lib.tariffstore.units import quantity_to_standard

from .const import (
    CONF_GAS_FIGURES,
    CONF_GAS_FROM,
    CONF_HEATING_VALUE,
    CONF_KWH_PER_M3,
    CONF_PRESSURE_FACTOR,
)

# More bills than the history is kept for. The oldest figure held stands for the days before it.
MAX_FIGURES = 60
_BILL_KEYS = (CONF_HEATING_VALUE, CONF_PRESSURE_FACTOR)


@dataclass(frozen=True)
class GasEnergy:
    """The kWh in a cubic metre from each day, oldest first. The first has no day: it is for all
    the days before the second."""

    figures: tuple[tuple[date | None, float], ...]

    @property
    def latest(self) -> float:
        return self.figures[-1][1]

    def on(self, day: date) -> float:
        """The kWh in a cubic metre of the gas used on *day*."""
        found = self.figures[0][1]
        for since, kwh in self.figures[1:]:
            if since is not None and since <= day:
                found = kwh
        return found

    def to_storage(self) -> list[list[Any]]:
        return [[since.isoformat() if since else None, kwh] for since, kwh in self.figures]

    @classmethod
    def from_storage(cls, stored: Any) -> GasEnergy | None:
        """The saved figures, or None when there are none that can be read."""
        try:
            read = tuple(
                (date.fromisoformat(since) if since else None, float(kwh)) for since, kwh in stored
            )
        except (TypeError, ValueError):
            return None
        return cls(read) if read and all(kwh > 0 for _, kwh in read) else None


def gas_energy(options: Mapping[str, Any]) -> GasEnergy | None:
    """The figures in the options, or None when no figure was given."""
    if not options.get(CONF_KWH_PER_M3):
        return None
    rows = _rows(options)
    return GasEnergy.from_storage([[row["from"], row[CONF_KWH_PER_M3]] for row in rows])


def typed_figure(options: Mapping[str, Any], key: str) -> Any:
    """What the meter page starts *key* at: what was just typed, else the newest figure's."""
    if key in options:
        return options[key]
    rows = _rows(options)
    return rows[-1].get(key) if rows else None


def figure_error(typed: Mapping[str, Any], today: date) -> str | None:
    """Why the figures typed cannot be used, or None."""
    if typed.get(CONF_PRESSURE_FACTOR) and not typed.get(CONF_HEATING_VALUE):
        return "gas_needs_heating_value"
    since = typed.get(CONF_GAS_FROM)
    if since and date.fromisoformat(since) > today:
        return "gas_figure_not_started"
    return None


def with_figure(
    saved: Mapping[str, Any], typed: Mapping[str, Any], today: date
) -> dict[str, Any]:
    """The options for the figure on the page, put beside those *saved*.

    A new figure starts on the day typed, else today. The first one ever given is for every day.
    """
    kwh, bill = _figure(saved, typed)
    if kwh is None:
        return {CONF_KWH_PER_M3: None, CONF_GAS_FIGURES: None}
    rows, since = _rows(saved), typed.get(CONF_GAS_FROM)
    if not rows:
        rows = [{"from": None, CONF_KWH_PER_M3: kwh, **bill}]
    elif since or not isclose(kwh, rows[-1][CONF_KWH_PER_M3]):
        start = since or today.isoformat()
        kept = [row for row in rows if row["from"] != start]
        rows = sorted(
            [*kept, {"from": start, CONF_KWH_PER_M3: kwh, **bill}],
            key=lambda row: row["from"] or "",
        )
    else:
        rows = [*rows[:-1], {"from": rows[-1]["from"], CONF_KWH_PER_M3: kwh, **bill}]
    rows = rows[-MAX_FIGURES:]
    rows[0] = {**rows[0], "from": None}
    return {CONF_KWH_PER_M3: rows[-1][CONF_KWH_PER_M3], CONF_GAS_FIGURES: rows}


def _figure(
    saved: Mapping[str, Any], typed: Mapping[str, Any]
) -> tuple[float | None, dict[str, float]]:
    """The kWh in a cubic metre the page asks for, with the bill's own figures it came from.

    The page shows both ways to give it, so the one that was changed counts. The bill's figures
    count when both were, or neither.
    """
    rows = _rows(saved)
    held = rows[-1] if rows else {}
    kwh = typed.get(CONF_KWH_PER_M3) or None
    bill = {key: float(typed[key]) for key in _BILL_KEYS if typed.get(key)}
    same_bill = bill == {key: held[key] for key in _BILL_KEYS if key in held}
    new_kwh = kwh is not None and not isclose(kwh, held.get(CONF_KWH_PER_M3) or 0)
    if CONF_HEATING_VALUE in bill and not (same_bill and new_kwh):
        megajoules = Decimal(str(bill[CONF_HEATING_VALUE])) * Decimal(
            str(bill.get(CONF_PRESSURE_FACTOR, 1))
        )
        return round(float(quantity_to_standard(megajoules, "MJ", "energy")), 6), bill
    return None if kwh is None else float(kwh), {}


def _rows(options: Mapping[str, Any]) -> list[dict[str, Any]]:
    """The dated figures saved. One figure changed by an older version stands alone."""
    latest = options.get(CONF_KWH_PER_M3)
    if not latest:
        return []
    rows = list(options.get(CONF_GAS_FIGURES) or ())
    if rows and isclose(rows[-1][CONF_KWH_PER_M3], latest):
        return rows
    return [{"from": None, CONF_KWH_PER_M3: float(latest)}]
