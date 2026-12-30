"""What each day added to the bill, and to the saving.

A day costs the bill through that day less the bill through the day before, so the days add up to
the bill on a tariff with price steps too. The library works that out (`added_day`).
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any

from homeassistant.util import dt as dt_util
from utility_tariffs_lib.tariff import (
    DateRange,
    MissingLoad,
    PeriodBill,
    RangeSavings,
    SavingsOptions,
    SlotDay,
    SlotHistory,
    added_day,
    added_savings,
    priced_by_usage,
)

from .bill import add_bills
from .bill_lines import line_amounts
from .bill_period import bill_bounds, dates_mark, period_rules
from .coordinator import TariffData
from .in_force import in_force

MAX_DAYS = 62  # the most recent days listed, so a long bill period keeps the attribute small

type Mark = tuple[float, ...]


def today_of(data: TariffData) -> date:
    return dt_util.now().astimezone(data.definition.timezone).date()


def day_bill(
    history: SlotHistory, data: TariffData, options: Mapping[str, Any], day: date
) -> PeriodBill:
    """What *day* added to its bill, with a period charge shared by the days of the period."""
    bills = []
    for plan in in_force(data, options, day, today_of(data)):
        definition, rules = plan.on(day)
        bills.append(added_day(history, definition, day, rules))
    return bills[0] if len(bills) == 1 else add_bills(*bills)


def day_savings(
    history: SlotHistory, data: TariffData, options: Mapping[str, Any], day: date
) -> list[RangeSavings]:
    """What solar and a battery saved on *day*, on each plan the home is billed on. Empty when no
    house load was recorded that day. The battery's stored energy and wear are left out."""
    found = []
    try:
        for plan in in_force(data, options, day, today_of(data)):
            definition, rules = plan.on(day)
            found.append(
                added_savings(history, definition, DateRange(day, day), SavingsOptions(None, rules))
            )
    except (MissingLoad, ValueError):
        return []
    return found


@dataclass
class DayCache:
    """What was worked out for each day, kept until the day's energy or the tariff changes.

    Pricing a day reads its 48 half hours, and the days before it on a tariff with price steps.
    Only today's energy still moves, so the other days are priced once.
    """

    _data: TariffData | None = None  # held, so that its identity cannot be another's
    _dates: tuple[Any, ...] = ()  # the bill dates, as a day carries a share of its bill's charges
    _kept: dict[date, tuple[Mark, Any]] = field(default_factory=dict)

    def rows(
        self,
        history: SlotHistory,
        priced: tuple[TariffData, Mapping[str, Any]],
        span: tuple[date, date],
        work: Callable[[date], dict[str, Any] | None],
    ) -> list[dict[str, Any]]:
        """What *work* gives for each recorded day of *span*, without the days it gives None."""
        data, options = priced
        dates = dates_mark(options)
        if self._data is not data or self._dates != dates:
            self._data, self._dates, self._kept = data, dates, {}
        kept: dict[date, tuple[Mark, Any]] = {}
        for day, mark in _marks(history, data, options, span):
            held = self._kept.get(day)
            kept[day] = held if held is not None and held[0] == mark else (mark, work(day))
        self._kept = kept
        return [row for _mark, row in kept.values() if row is not None]


def _marks(
    history: SlotHistory, data: TariffData, options: Mapping[str, Any], span: tuple[date, date]
) -> list[tuple[date, Mark]]:
    """Each recorded day of *span* with what its cost rests on: its energy and, where the price
    depends on the energy used before it, that energy too."""
    first, last = span
    plans = [data.definition, *(plan.definition for plan in data.past_plans)]
    if data.pair is not None:
        plans.append(data.pair.definition)
    stepped = any(priced_by_usage(plan.total) for plan in plans)
    if stepped:
        rules = period_rules(options, data.is_holiday)
        first = bill_bounds(data.definition, rules, first)[0]
    counted: Mark = (0.0, 0.0)
    found = []
    for day in history.between(first, last):
        energy = _energy(day)
        if stepped:
            counted = (counted[0] + energy[0], counted[1] + energy[2])
        if day.coverage > 0 and day.day >= span[0]:
            found.append((day.day, (*energy, *counted)))
    return found


def _energy(day: SlotDay) -> Mark:
    return day.total("import"), day.total("export"), day.total("house")


@dataclass
class DayRows:
    """The bill day by day, as the bill sensors list it."""

    _cache: DayCache = field(default_factory=DayCache)

    def rows(
        self,
        history: SlotHistory,
        data: TariffData,
        options: Mapping[str, Any],
        span: tuple[date, date],
    ) -> list[dict[str, Any]]:
        """One row for each recorded day of *span*. A day with a half hour that waits for its
        price has none, so a day is never shown at less than it cost."""

        def row(day: date) -> dict[str, Any] | None:
            bill = day_bill(history, data, options, day)
            return None if bill.unpriced else {
                "date": day.isoformat(),
                "total": round(float(bill.priced.total), 4),
                "lines": {
                    label: round(float(amount), 4)
                    for label, amount in line_amounts([bill]).items()
                },
            }

        first, last = span
        recent = max(first, last - timedelta(days=MAX_DAYS - 1))
        return self._cache.rows(history, (data, options), (recent, last), row)


@dataclass
class DaySavings:
    """The saving day by day."""

    _cache: DayCache = field(default_factory=DayCache)

    def rows(
        self,
        history: SlotHistory,
        data: TariffData,
        options: Mapping[str, Any],
        span: tuple[date, date],
    ) -> list[dict[str, Any]]:
        """What each day of *span* cost, and would have cost without the system.

        The battery's stored energy and wear are not split by day, so `saved` is the difference
        of the bills. Days without a recorded house load are left out, not shown as zero.
        """

        def row(day: date) -> dict[str, Any] | None:
            savings = day_savings(history, data, options, day)
            if not savings or any(
                bill.unpriced for s in savings
                for bill in (*s.actual.pieces, *s.without_system.pieces)
            ):
                return None
            return {
                "date": day.isoformat(),
                "paid": float(sum(s.actual.total for s in savings)),
                "would_have_paid": float(sum(s.without_system.total for s in savings)),
                "saved": float(sum(s.bill_difference for s in savings)),
            }

        first, last = span
        recent = max(first, last - timedelta(days=MAX_DAYS - 1))
        return self._cache.rows(history, (data, options), (recent, last), row)
