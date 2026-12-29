"""The saving from solar and a battery in the current bill period, from the recorded history."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from utility_tariffs_lib.tariff import (
    Battery,
    RevisedBill,
    RevisedSavings,
    SavingsOptions,
    SlotDay,
    SlotHistory,
    bill_period_bounds,
    definition_savings_revised,
    price_period_revised,
)

from .bill import joined
from .bill_period import period_dates
from .const import CONF_BATTERY_CAPACITY, CONF_BATTERY_WEAR
from .coordinator import TariffData
from .in_force import InForce, in_force

_CENT = Decimal("0.01")
LOOKBACK_DAYS = 7  # how far back to look for the charge the battery had when the period began


def opening_charge(history: SlotHistory, first_day: date, through: date) -> float | None:
    """The battery charge when the period began.

    The last reading before the period, else the first reading inside it, which counts the
    change in stored energy from when it was first seen.
    """
    start = first_day - timedelta(days=LOOKBACK_DAYS)
    earlier = [_readings(day) for day in history.between(start, first_day - timedelta(days=1))]
    if any(earlier):
        return next(r[-1] for r in reversed(earlier) if r)
    inside = [_readings(day) for day in history.between(first_day, through)]
    return next((r[0] for r in inside if r), None)


def _readings(day: SlotDay) -> list[float]:
    return [v for v in day.soc_pct if v is not None]


def battery_of(options: Mapping[str, Any], opening: float | None) -> Battery | None:
    capacity = options.get(CONF_BATTERY_CAPACITY)
    if not capacity:
        return None
    return Battery(float(capacity), opening, float(options.get(CONF_BATTERY_WEAR, 0.0)))


@dataclass(frozen=True)
class Savings:
    """The saving over a bill period so far, each day under the plan and the prices in force."""

    actual: RevisedBill
    without_system: RevisedBill  # the whole house load bought from the grid
    bill_difference: Decimal
    stored_energy_value: Decimal
    battery_wear: Decimal
    total: Decimal  # bill_difference + stored_energy_value - battery_wear

    @property
    def coverage(self) -> float:
        return self.actual.coverage


def _whole(saving: RevisedSavings) -> Savings:
    parts = [part for _revision, part in saving.pieces]
    zero = Decimal(0)
    return Savings(
        saving.actual,
        saving.without_system,
        sum((part.bill_difference for part in parts), zero),
        sum((part.stored_energy_value for part in parts), zero),
        sum((part.battery_wear for part in parts), zero),
        saving.total,
    )


def add_savings(network: Savings, supply: Savings) -> Savings:
    """The savings of two plans billed over the same readings, as one.

    Each plan prices the same energy, so the two bills and the value of the stored energy add. The
    wear is the battery's, not a plan's, so it is counted once.
    """
    difference = network.bill_difference + supply.bill_difference
    stored = network.stored_energy_value + supply.stored_energy_value
    return Savings(
        joined(network.actual, supply.actual),
        joined(network.without_system, supply.without_system),
        difference,
        stored,
        network.battery_wear,
        difference + stored - network.battery_wear,
    )


def saving_so_far(
    history: SlotHistory, data: TariffData, options: Mapping[str, Any], now: datetime
) -> Savings | None:
    """The saving this bill period so far, or None while no house load has been recorded.

    Both bills are priced as the bill so far is, each day under the plan and the prices in force
    on it. For a network plan and a supply plan, the savings of each are added.
    """
    today = now.astimezone(data.definition.timezone).date()
    found = []
    for plan in in_force(data, options, today, today):
        battery = battery_of(options, opening_charge(history, _first_day(plan, today), today))
        try:
            saving = definition_savings_revised(
                history, plan.plans, today, SavingsOptions(battery, plan.rules)
            )
        except ValueError:
            return None
        found.append(_whole(saving))
    return found[0] if len(found) == 1 else add_savings(*found)


def _first_day(plan: InForce, day: date) -> date:
    """The first day of the bill period that holds *day*."""
    start_day, months, start_month = period_dates(plan.plans[-1].definition, plan.rules)
    return bill_period_bounds(start_day, day, months, start_month)[0]


def battery_saving(
    history: SlotHistory, data: TariffData, options: Mapping[str, Any], saving: Savings
) -> Decimal:
    """The part of the saving the battery made, so the rest is solar.

    Each half hour is priced again as if there were no battery. What the home took from the grid
    and gave to it would then change by what the battery gave back, less what it took in, so the
    grid exchange is the import less the export, plus the discharge, less the charge. A positive
    exchange is imported and a negative one exported. The bill that gives is compared with the
    bill paid. Then the change in stored energy is added and the wear taken off, as in the whole
    saving. It needs the charge meter, because without it grid energy that charged the battery
    would count as saved. With no battery discharge recorded the battery saved nothing.
    """
    actual = saving.actual
    through = actual.latest.through
    first = actual.pieces[0][1]
    days = history.between(first.priced_from or first.first_day, through)
    if not any(day.total("battery_discharge") for day in days):
        return Decimal(0)
    without = SlotHistory.from_days(history.tz, [_without_battery(day) for day in days])
    total = sum(
        (
            price_period_revised(without, plan.plans, through, plan.rules).total
            for plan in in_force(data, options, through, through)
        ),
        Decimal(0),
    )
    difference = (total - actual.total).quantize(_CENT, ROUND_HALF_UP)
    return difference + saving.stored_energy_value - saving.battery_wear


def _without_battery(day: SlotDay) -> SlotDay:
    """The day's grid flows if the battery had not charged or discharged."""
    flows = dict(day.flows)
    zeros = [0.0] * len(day.flows["import"])
    taken, given = day.flows["import"], day.flows.get("export", zeros)
    out, into = day.flows["battery_discharge"], day.flows.get("battery_charge", zeros)
    net = [i - e + d - c for i, e, d, c in zip(taken, given, out, into, strict=True)]
    flows["import"] = [max(n, 0.0) for n in net]
    flows["export"] = [max(-n, 0.0) for n in net]
    return replace(day, flows=flows)
