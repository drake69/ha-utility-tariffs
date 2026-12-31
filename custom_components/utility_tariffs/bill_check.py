"""Sets a supplier's bill against what the meters recorded over exactly the same days.

The meters' history is priced for the bill's days, each under the plan and the prices in force on
it, with a standing charge shared by those days. A bill whose days the history does not cover is
left unmatched: the bill is never split or scaled by a guess, because a figure on part of a bill
says nothing about the whole.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import timedelta
from decimal import Decimal
from typing import Any

from utility_tariffs_lib.tariff import (
    DateRange,
    PeriodRules,
    RangeBill,
    Revision,
    SlotHistory,
    price_range,
)

from .bill_period import plan_rules
from .coordinator import TariffData
from .discounts import with_discounts
from .in_force import views_of
from .plan_memory import plans_between
from .slot_length import half_hours_of

WHOLE_BILL = 0.95  # the share of the bill's time the history must hold to be a match
SLOTS_A_DAY = 48
KWH_PLACES = 3
MONEY_PLACES = 2


@dataclass(frozen=True)
class BillCheck:
    """The bill against the meters. `matched` is False when the history does not cover the bill."""

    matched: bool
    coverage: float
    metered_total: Decimal | None = None
    metered_kwh: Decimal | None = None


def _dated_plans(
    data: TariffData, options: Mapping[str, Any], span: DateRange
) -> list[list[Revision]]:
    """What prices each day of *span*, the oldest first, for each plan the home is billed on."""
    found = []
    for number, (view, _own) in enumerate(views_of(data, options)):
        held = view.own_revisions or view.history
        if held and not view.own_revisions and number == 0:  # a supply plan has no discounts
            held = tuple(with_discounts(held, options))
        now = held or (Revision(span.first, view.definition),)
        found.append(plans_between(view.past_plans, now, (span.first, span.through)))
    return found


def _priced(
    history: SlotHistory, plans: Sequence[Revision], span: DateRange, rules: PeriodRules
) -> list[RangeBill]:
    """The days of *span* under the plan in force on each, one bill for each stretch of days."""
    ends = [plan.first_day - timedelta(days=1) for plan in plans[1:]] + [span.through]
    return [
        price_range(history, plan.definition, DateRange(plan.first_day, end), rules)
        for plan, end in zip(plans, ends, strict=True)
    ]


def _coverage(bills: Sequence[RangeBill]) -> float:
    """The share of the time that was recorded and has a price."""
    days = sum(bill.span.days for bill in bills)
    seen = sum(bill.coverage * bill.span.days for bill in bills)
    waiting = sum(half_hours_of(piece.unpriced) for bill in bills for piece in bill.pieces)
    return max(0.0, seen - waiting / SLOTS_A_DAY) / days


def check_period(
    history: SlotHistory,
    data: TariffData,
    options: Mapping[str, Any],
    span: DateRange,
) -> BillCheck:
    """What the meters recorded over *span*, each day under the plan and the prices in force then.

    A network plan and a supply plan are priced separately over the same days and added.
    """
    rules = plan_rules(options, data)
    parts = [
        _priced(history, plans, span, rules) for plans in _dated_plans(data, options, span)
    ]
    coverage = min(_coverage(bills) for bills in parts)
    if coverage < WHOLE_BILL:
        return BillCheck(False, coverage)
    kwh = [piece.import_kwh_by_band.values() for bill in parts[0] for piece in bill.pieces]
    return BillCheck(
        True,
        coverage,
        round(sum((bill.total for bills in parts for bill in bills), Decimal(0)), MONEY_PLACES),
        round(sum((sum(bands, Decimal(0)) for bands in kwh), Decimal(0)), KWH_PLACES),
    )


def difference(billed: Decimal, metered: Decimal) -> tuple[Decimal, Decimal | None]:
    """Billed less metered, and as a percentage of the metered figure (None when that is zero)."""
    gap = billed - metered
    return gap, (None if metered == 0 else round(gap / metered * 100, 1))
