"""The day solar and a battery have saved what they cost, as a forecast.

It takes what each saved over the last 365 whole days, at the prices of the plan followed now, and
carries that on from the day it was installed. Nothing is shown until a year is recorded with the
equipment in place, because a summer or a winter alone says little about a year. The savings come
from `rolling`, so nothing here multiplies a price by a kWh.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

from utility_tariffs_lib.tariff import DateRange, SlotHistory

from .const import (
    CONF_BATTERY_CHARGE_ENERGY,
    CONF_BATTERY_COST,
    CONF_BATTERY_DISCHARGE_ENERGY,
    CONF_BATTERY_INSTALLED,
    CONF_SOLAR_COST,
    CONF_SOLAR_INSTALLED,
)
from .coordinator import TariffData
from .rolling import battery_over, saving_over

YEAR_DAYS = 365
DAYS_NEEDED = 350  # of the last 365: a gap of two weeks is let pass
MAX_YEARS = 100  # beyond this a date says nothing
SOLAR, BATTERY = "solar", "battery"
_OPTIONS = {
    SOLAR: (CONF_SOLAR_COST, CONF_SOLAR_INSTALLED),
    BATTERY: (CONF_BATTERY_COST, CONF_BATTERY_INSTALLED),
}


@dataclass(frozen=True)
class Equipment:
    """What the home paid for its solar or its battery, and when it was installed."""

    cost: Decimal
    installed: date


@dataclass(frozen=True)
class YearSaving:
    """What each saved over the last 365 whole days."""

    solar: Decimal
    battery: Decimal


@dataclass(frozen=True)
class Payback:
    """What one year's saving says about the cost."""

    day: date | None  # None when it saves nothing, or too little to ever pay back
    years: float | None  # from the day it was installed
    saved: Decimal  # since it was installed, had every year saved the same


def equipment_of(options: Mapping[str, Any], part: str) -> Equipment | None:
    """The cost and the day typed for solar or the battery, or None without both."""
    cost_key, day_key = _OPTIONS[part]
    cost, day = options.get(cost_key), options.get(day_key)
    if not cost or not day:
        return None
    return Equipment(Decimal(str(cost)), date.fromisoformat(day))


def last_year(today: date) -> DateRange:
    """The last 365 whole days."""
    return DateRange.last(YEAR_DAYS, today - timedelta(days=1))


def year_saving(
    history: SlotHistory, data: TariffData, options: Mapping[str, Any], span: DateRange
) -> YearSaving | None:
    """The saving of solar and of the battery over the year, or None before a year is recorded.
    Without both battery meters the parts cannot be told apart, so all of it is solar's."""
    if len(history.between(span.first, span.through)) < DAYS_NEEDED:
        return None
    whole = saving_over(history, data, options, span)
    if whole is None:
        return None
    split = options.get(CONF_BATTERY_DISCHARGE_ENERGY) and options.get(CONF_BATTERY_CHARGE_ENERGY)
    battery = battery_over(history, data, options, span) if split else Decimal(0)
    return YearSaving(whole.total - battery, battery)


def payback(equipment: Equipment, yearly: Decimal, today: date) -> Payback:
    """When *equipment* has paid for itself, if it saves *yearly* in every year."""
    age = Decimal((today - equipment.installed).days) / YEAR_DAYS
    saved = yearly * age
    years = equipment.cost / yearly if yearly > 0 else None
    if years is None or years > MAX_YEARS:
        return Payback(None, None, saved)
    day = equipment.installed + timedelta(days=round(years * YEAR_DAYS))
    return Payback(day, round(float(years), 1), saved)
