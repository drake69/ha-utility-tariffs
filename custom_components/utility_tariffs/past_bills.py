"""Every whole bill the history holds, line by line and day by day, for the dashboard.

The Last bill sensor lists the totals of the earlier bills. This gives the lines of each, the
energy behind each line, what selling paid, and what the bill would have been with every kWh the
home used bought from the grid. Each is priced under the plan in force then, as `earlier_bills`
prices it.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta
from decimal import Decimal
from itertools import pairwise
from typing import Any

from utility_tariffs_lib.tariff import (
    BillFigures,
    PeriodBill,
    RevisedBill,
    SavingsOptions,
    SlotHistory,
    TariffDefinition,
    definition_savings,
    explain_change,
)

from .bill import earlier_bills, in_step, is_priced, network_view, supply_view
from .bill_days import DayCache, day_bill
from .bill_ends import against_meters, saved_ends
from .bill_lines import line_amounts, pieces_of, revised_lines
from .bill_period import plan_rules
from .bill_summary import line_kinds
from .coordinator import TariffData
from .plan_memory import name_on
from .plan_ranker import WHOLE_BILL

SOLD = "export_credit"
FEED_ENERGY = "series_energy"


@dataclass(frozen=True)
class Home:
    """What pricing a bill needs besides the bill itself."""

    history: SlotHistory
    data: TariffData
    options: Mapping[str, Any]
    title: str


def kinds_of(pieces: list[PeriodBill]) -> dict[str, str]:
    """The kind of each line of a bill, by its name."""
    return {name: kind for p in pieces for name, kind in line_kinds("bill", p.priced.root).items()}


def span_of(bill: RevisedBill) -> tuple[date, date]:
    """The first and the last day a bill prices."""
    first = bill.pieces[0][1]
    return first.priced_from or first.first_day, bill.latest.through


def detailed_lines(home: Home, bill: RevisedBill) -> list[dict[str, Any]]:
    """Each line that adds to the bill, with its kind and the energy or the days behind it."""
    pieces = pieces_of(bill)
    kinds = kinds_of(pieces)
    used: dict[str, float] = {}
    for piece in pieces:
        for band, kwh in piece.import_kwh_by_band.items():
            used[band] = used.get(band, 0.0) + float(kwh)
    sold = [name for name, kind in kinds.items() if kind == SOLD]
    if len(sold) == 1:  # the history does not split what was sold between several prices
        used[sold[0]] = sum(day.total("export") for day in home.history.between(*span_of(bill)))
    fed = [name for name, kind in kinds.items() if kind == FEED_ENERGY]
    if len(fed) == 1:  # a price feed has no bands, so its line is all the energy bought
        used[fed[0]] = float(sum(sum(piece.import_kwh_by_band.values()) for piece in pieces))
    days = sum(piece.days for piece in pieces)
    return [
        {
            "line": line["line"],
            "paid": round(line["paid"], 4),
            "kind": kinds.get(line["line"]),
            "kwh": round(used[line["line"]], 3) if line["line"] in used else None,
            "days": days if kinds.get(line["line"]) == "per_day" else None,
        }
        for line in revised_lines(pieces)
        if not line["included"]
    ]


def sold_in(lines: Mapping[str, float], kinds: Mapping[str, str]) -> float:
    """What selling paid in a set of lines, as a positive amount."""
    return -sum(amount for name, amount in lines.items() if kinds.get(name) == SOLD) or 0.0


def day_rows(home: Home, bill: RevisedBill, kept: DayCache | None = None) -> list[dict[str, Any]]:
    """What each recorded day of a bill added to it, and what selling paid on it.

    The days add up to the bill. A day that waits for a published price is left out. *kept* holds
    the rows already priced, as only today's energy still moves.
    """
    return rows_in(home, span_of(bill), DayCache() if kept is None else kept)


def rows_in(home: Home, span: tuple[date, date], kept: DayCache) -> list[dict[str, Any]]:
    """What each recorded day from the first to the last added to the bill it falls in."""
    return kept.rows(
        home.history, (home.data, home.options), span, lambda day: _day_row(home, day)
    )


def _day_row(home: Home, day: date) -> dict[str, Any] | None:
    bill = day_bill(home.history, home.data, home.options, day)
    if bill.unpriced:
        return None
    lines = {name: float(amount) for name, amount in line_amounts([bill]).items()}
    return {
        "date": day.isoformat(),
        "total": round(float(bill.priced.total), 4),
        "sold": round(sold_in(lines, line_kinds("bill", bill.priced.root)), 4),
    }


def without_system(home: Home, bill: RevisedBill) -> float | None:
    """The bill had every kWh the home used come from the grid.

    None with no home use meter, or where it recorded too little of the bill to say. A pair of
    plans that was changed inside the history is left out too, as its bill is held in one piece.
    """
    if home.data.pair is not None:
        if home.data.past_plans:
            return None
        shared = in_step(home.data, home.options)
        views = (network_view(home.data), supply_view(home.data))
        parts = [
            _without(replace(home, data=view, options=shared), bill.latest, view.definition)
            for view in views
        ]
    else:
        parts = [_without(home, piece, rev.definition) for rev, piece in bill.pieces]
    known = [part for part in parts if part is not None]
    return float(sum(known, Decimal(0))) if len(known) == len(parts) else None


def _home_use_recorded(home: Home, piece: PeriodBill) -> bool:
    """True when the home use meter recorded nearly every day of the bill that any meter did."""
    days = home.history.between(piece.priced_from or piece.first_day, piece.through)
    seen = [day for day in days if day.coverage > 0]
    return bool(seen) and sum(day.total("house") > 0 for day in seen) >= WHOLE_BILL * len(seen)


def _without(home: Home, piece: PeriodBill, definition: TariffDefinition) -> Decimal | None:
    if not _home_use_recorded(home, piece):
        return None
    rules = replace(
        plan_rules(home.options, home.data),
        since=piece.priced_from or piece.first_day,
    )
    saving = definition_savings(
        home.history, definition, piece.through, SavingsOptions(None, rules)
    )
    return saving.without_system.priced.total if is_priced(saving.without_system) else None


def _summary(home: Home, bill: RevisedBill) -> dict[str, Any]:
    pieces, latest = pieces_of(bill), bill.latest
    last_day, saved = latest.next_first_day - timedelta(days=1), saved_ends(home.options)
    billed = saved.get(last_day)
    lines = detailed_lines(home, bill)
    without = without_system(home, bill)
    return {
        "start": pieces[0].first_day.isoformat(),
        "end": last_day.isoformat(),
        "confirmed": last_day in saved,
        "billed": billed,
        **against_meters(bill, billed),
        "days": sum(piece.days for piece in pieces),
        "whole": bill.coverage >= WHOLE_BILL,
        "coverage": round(bill.coverage, 3),
        "waiting": len(bill.unpriced),
        "total": round(float(bill.total), 2),
        "sold": round(
            sold_in({x["line"]: x["paid"] for x in lines}, {x["line"]: x["kind"] for x in lines}), 2
        ),
        "without": None if without is None else round(without, 2),
        "kwh": round(float(sum(sum(p.import_kwh_by_band.values()) for p in pieces)), 2),
        "plan": name_on(home.data.past_plans, home.title, latest.through),
        "price_changed": len({id(revision.definition) for revision, _piece in bill.pieces}) > 1,
        "lines": lines,
    }


def past_bills(home: Home, now: datetime) -> list[dict[str, Any]]:
    """Each whole bill period before this one, the oldest first."""
    found = earlier_bills(home.history, home.data, home.options, now)
    bills = [_summary(home, bill) for bill in reversed(found)]
    for bill in bills[:1]:
        bill["why"] = {}
    for before, after in pairwise(bills):
        after["why"] = _why(before, after)
    return bills


def _why(before: dict[str, Any], after: dict[str, Any]) -> dict[str, float]:
    """What made a bill differ from the one before. Empty unless both are whole and priced."""
    if not all(bill["whole"] and not bill["waiting"] for bill in (before, after)):
        return {}
    parts = explain_change(_figures(before), _figures(after))
    return {name: float(amount) for name, amount in parts.items()}


def _figures(bill: Mapping[str, Any]) -> BillFigures:
    lines = [(line["kind"], Decimal(str(line["paid"]))) for line in bill["lines"]]
    return BillFigures(bill["days"], Decimal(str(bill["kwh"])), lines)


def past_bill_days(home: Home, now: datetime, end: date) -> list[dict[str, Any]]:
    """The days of the earlier bill that ends on *end*, or none when no such bill is held."""
    for bill in earlier_bills(home.history, home.data, home.options, now):
        if bill.latest.next_first_day - timedelta(days=1) == end:
            return day_rows(home, bill)
    return []
