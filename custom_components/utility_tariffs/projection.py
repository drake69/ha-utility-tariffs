"""Where the bill is heading, if the days left use what the recent days did.

The energy of the recent days is carried forward and the whole period priced with it, so a tariff
with price steps goes through the steps still to come. The library prices it (`projected_period`).
It is a pace, not a forecast: it knows nothing of the weather, a holiday or a price change still
to come.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

from utility_tariffs_lib.tariff import (
    PeriodBill,
    RevisedBill,
    SlotDay,
    SlotHistory,
    price_period,
    projected_period,
)
from utility_tariffs_lib.tariff.savings import all_from_grid

from .bill_lines import line_amounts
from .bill_summary import line_kinds
from .coordinator import TariffData
from .in_force import in_force

PROJECTION_DAYS = 7  # the recent whole days whose average sets the pace


@dataclass(frozen=True)
class Projection:
    """What the days left are heading to add to the bill so far."""

    total: Decimal
    lines: Mapping[str, Decimal]  # what each line of the bill gains
    kinds: Mapping[str, str]  # the kind of each line


def projection(
    history: SlotHistory, data: TariffData, options: Mapping[str, Any], bill: RevisedBill
) -> Projection | None:
    """What the rest of the period adds to *bill*, or None while no whole day before today is
    recorded on the plan followed now."""
    latest = bill.latest
    through = latest.through
    counted = _counted_to(history, bill)
    if counted >= latest.next_first_day - timedelta(days=1):
        return Projection(Decimal(0), {}, {})
    plans = in_force(data, options, through, through)
    pace = _recent_days(history, data, bill)
    if not pace:
        return None
    ends, starts = [], []
    for plan in plans:
        definition, rules = plan.on(through)
        ends.append(projected_period(history, definition, counted, pace, rules))
        starts.append(price_period(history, definition, through, rules))
    return _between(starts, ends)


def _counted_to(history: SlotHistory, bill: RevisedBill) -> date:
    """The last day of the bill with energy in it. The pace carries on from the day after.

    That is today for a meter read live. A meter whose history comes late has days up to today
    that hold nothing yet, and those are still to come.
    """
    latest = bill.latest
    days = history.between(latest.priced_from or latest.first_day, latest.through)
    return max((day.day for day in days if day.coverage > 0), default=latest.through)


def _between(starts: Sequence[PeriodBill], ends: Sequence[PeriodBill]) -> Projection:
    before, after = line_amounts(starts), line_amounts(ends)
    return Projection(
        sum((e.priced.total for e in ends), Decimal(0))
        - sum((s.priced.total for s in starts), Decimal(0)),
        {label: amount - before.get(label, Decimal(0)) for label, amount in after.items()},
        {k: v for end in ends for k, v in line_kinds("bill", end.priced.root).items()},
    )


def _recent_days(history: SlotHistory, data: TariffData, bill: RevisedBill) -> list[SlotDay]:
    """The last whole days of the bill that were recorded and have every price."""
    first_piece, through = bill.pieces[0][1], bill.latest.through
    first = first_piece.priced_from or first_piece.first_day
    if data.past_plans:  # days on the plan before set no pace for the days to come
        first = max(first, data.past_plans[-1].until)
    zone = data.definition.timezone
    waiting: set[date] = {start.astimezone(zone).date() for start in bill.unpriced}
    days = history.between(first, through - timedelta(days=1))
    return [d for d in days if d.coverage > 0 and d.day not in waiting][-PROJECTION_DAYS:]


def from_the_grid(history: SlotHistory, bill: RevisedBill) -> SlotHistory:
    """The days of *bill* with every kWh the home used bought from the grid."""
    first = bill.pieces[0][1]
    days = history.between(first.priced_from or first.first_day, bill.latest.through)
    return SlotHistory.from_days(history.tz, [all_from_grid(day) for day in days])


def projected_total(bill: RevisedBill, ahead: Projection | None) -> float | None:
    """The bill for the whole period, or None while there is no pace."""
    return None if ahead is None else float(bill.total + ahead.total)


def with_projection(
    lines: Sequence[dict[str, Any]], ahead: Projection | None
) -> list[dict[str, Any]]:
    """Each line with what it is heading for. `projected` is None while there is no pace. A line
    the days left are heading for and the bill so far lacks is added with nothing paid."""
    if ahead is None:
        return [{**line, "projected": None} for line in lines]
    known = {line["line"] for line in lines}
    extra = [
        {"line": label, "paid": 0.0, "included": False}
        for label in ahead.lines if label not in known
    ]
    return [
        {**line, "projected": line["paid"] + float(ahead.lines.get(line["line"], Decimal(0)))}
        for line in [*lines, *extra]
    ]
