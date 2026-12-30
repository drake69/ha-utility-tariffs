"""Cost and saving over the last day, 30 days and 365 days, priced by the tariff library.

`added_range` and `added_savings` price a span of days one bill period at a time, so a window
that crosses a bill date shares the standing charge by the days priced, and a day on a tariff with
price steps costs what it added to its bill. Nothing here multiplies a
price by a kWh. A window is whole local days that end today, so the shortest is today so far.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, replace
from datetime import datetime
from decimal import Decimal
from typing import Any

from utility_tariffs_lib.tariff import (
    DateRange,
    MissingLoad,
    PeriodRules,
    SavingsOptions,
    SlotHistory,
    TariffDefinition,
    added_range,
    added_savings,
)

from .bill import MAX_WAITING
from .coordinator import TariffData
from .in_force import InForce, in_force
from .savings import battery_of, opening_charge, without_battery

WINDOW_DAYS = (1, 30, 365)
ON_BY_DEFAULT = 30


@dataclass(frozen=True)
class WindowFigure:
    """One figure over a window, with how much of the window the history holds."""

    total: Decimal
    without: Decimal | None  # the bill without the system, for a saving
    days_in_window: int
    days_covered: int
    coverage: float
    waiting: int = 0  # half hours whose price is not published yet, left out of the figure

    @property
    def share(self) -> float | None:
        """The saving as a percentage of the bill without the system, or None when that is zero."""
        if self.without is None or self.without <= 0:
            return None
        return round(float(100 * self.total / self.without), 1)


def window_span(data: TariffData, now: datetime, days: int) -> DateRange:
    return DateRange.last(days, now.astimezone(data.definition.timezone).date())


def _whole_enough(waiting: int, span: DateRange) -> bool:
    """Whether a window has a price for enough of its half hours. A single day needs them all, so
    today is never shown at less than it cost."""
    return waiting <= (MAX_WAITING if span.days > 1 else 0)


def _dated(plan: InForce, span: DateRange) -> tuple[TariffDefinition, PeriodRules]:
    """The plan followed now, with the rules that price *span* as its bill does. Price steps count
    from a price change inside the bill, unless the window reaches back before it."""
    definition, rules = plan.on(span.through)
    begins = rules.since
    return definition, rules if begins is None or begins <= span.first else replace(
        rules, since=None
    )


def cost_over(
    history: SlotHistory, data: TariffData, options: Mapping[str, Any], span: DateRange
) -> WindowFigure | None:
    """What the recorded use over *span* costs under the plan followed now, or None for a
    connected load charge with no load set, as for the bill, or with prices still to come."""
    try:
        bills = [
            added_range(history, definition, span, rules)
            for definition, rules in (
                _dated(plan, span)
                for plan in in_force(data, options, span.through, span.through)
            )
        ]
    except MissingLoad:
        return None
    waiting = {start for bill in bills for piece in bill.pieces for start in piece.unpriced}
    if not _whole_enough(len(waiting), span):
        return None
    return WindowFigure(
        sum((b.total for b in bills), Decimal(0)), None, span.days,
        bills[0].days_recorded, min(b.coverage for b in bills), len(waiting),
    )


def battery_over(
    history: SlotHistory, data: TariffData, options: Mapping[str, Any], span: DateRange
) -> Decimal:
    """The part of the saving over *span* the battery made, as `battery_saving` finds it for a
    bill. It needs a house load, as the whole saving does."""
    days = history.between(span.first, span.through)
    if not any(day.total("battery_discharge") for day in days):
        return Decimal(0)
    without = SlotHistory.from_days(history.tz, [without_battery(day) for day in days])
    battery = battery_of(options, opening_charge(history, span.first, span.through))
    total, wear = Decimal(0), Decimal(0)
    for plan in in_force(data, options, span.through, span.through):
        definition, rules = _dated(plan, span)
        saved = added_savings(history, definition, span, SavingsOptions(battery, rules))
        total += added_range(without, definition, span, rules).total - saved.actual.total
        total += saved.stored_energy_value
        wear = saved.battery_wear  # the battery's, not a plan's, so a pair counts it once
    return total - wear


def saving_over(
    history: SlotHistory, data: TariffData, options: Mapping[str, Any], span: DateRange
) -> WindowFigure | None:
    """What solar and a battery saved over *span*, or None with no house load."""
    battery = battery_of(options, opening_charge(history, span.first, span.through))
    try:
        savings = [
            added_savings(history, definition, span, SavingsOptions(battery, rules))
            for definition, rules in (
                _dated(plan, span)
                for plan in in_force(data, options, span.through, span.through)
            )
        ]
    except ValueError:
        return None
    waiting = {
        start for saving in savings
        for piece in (*saving.actual.pieces, *saving.without_system.pieces)
        for start in piece.unpriced
    }
    if not _whole_enough(len(waiting), span):
        return None
    # Each plan prices the same energy, so the differences and the stored energy add. The wear is
    # the battery's, not a plan's, so a pair counts it once.
    total = sum((s.bill_difference + s.stored_energy_value for s in savings), Decimal(0))
    total -= savings[0].battery_wear
    return WindowFigure(
        total, sum((s.without_system.total for s in savings), Decimal(0)), span.days,
        savings[0].actual.days_recorded, min(s.coverage for s in savings), len(waiting),
    )
