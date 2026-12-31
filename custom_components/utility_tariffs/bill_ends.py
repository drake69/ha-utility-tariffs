"""The last days of real bills, given by the household when a bill comes.

A supplier reads the meter a few days early or late, so a rule only estimates where a bill ends.
Each last day saved here is kept in the tariff's settings (`bill_ends`), with the bill's total when
it was given. The library puts the estimates around them (`BillDates`). The dashboard and the
actions `set_bill_end` and `remove_bill_end` both come through here.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from typing import TYPE_CHECKING, Any

from homeassistant.util import dt as dt_util

from .bill import bill_through, in_step
from .bill_check import difference
from .bill_period import bill_bounds, period_rules
from .const import CONF_BILL_ENDS
from .plan_ranker import WHOLE_BILL
from .slot_length import half_hours_of

if TYPE_CHECKING:
    from utility_tariffs_lib.tariff import RevisedBill

    from .coordinator import TariffCoordinator, TariffData

MAX_ENDS = 40  # more than three years of monthly bills, and the history holds a little over one
IN_THE_FUTURE = "bill_end_future"
OUTSIDE = "bill_end_outside"
NOT_SAVED = "bill_end_not_saved"


class BillEndRefused(ValueError):
    """A last day that cannot be saved. `key` names the reason, as `strings.json` words it."""

    def __init__(self, key: str) -> None:
        super().__init__(key)
        self.key = key


@dataclass(frozen=True)
class BillEnd:
    """The last day of a bill, and its total if the household gave one."""

    last_day: date
    amount: Decimal | None = None

    def saved(self) -> dict[str, Any]:
        amount = None if self.amount is None else round(float(self.amount), 2)
        return {"last_day": self.last_day.isoformat(), "amount": amount}


def saved_ends(options: Mapping[str, Any]) -> dict[date, float | None]:
    """The total given for each saved last day, or None, the oldest first."""
    ends = {date.fromisoformat(e["last_day"]): e["amount"] for e in options.get(CONF_BILL_ENDS, ())}
    return dict(sorted(ends.items()))


def bounds_on(data: TariffData, options: Mapping[str, Any], day: date) -> tuple[date, date]:
    """The first and the last day of the bill that holds *day*."""
    shared = options if data.pair is None else in_step(data, options)
    first, following = bill_bounds(data.definition, period_rules(shared, data.is_holiday), day)
    return first, following - timedelta(days=1)


def with_end(
    data: TariffData, options: Mapping[str, Any], end: BillEnd, replaces: date | None
) -> dict[str, Any]:
    """The settings with *end* saved.

    *replaces* is the last day the bill has now, estimated or saved. Without it, a last day saved
    less than half a bill away is taken to be the same bill's.
    """
    if end.last_day > dt_util.now().astimezone(data.definition.timezone).date():
        raise BillEndRefused(IN_THE_FUTURE)
    held = saved_ends(options)
    if replaces is None:
        first, last = bounds_on(data, options, end.last_day)
        near = (last - first).days / 2
        held = {day: v for day, v in held.items() if abs((day - end.last_day).days) >= near}
    else:
        held.pop(replaces, None)
    known = sorted({**held, end.last_day: end.saved()["amount"]}.items())[-MAX_ENDS:]
    changed = {
        **options,
        CONF_BILL_ENDS: [{"last_day": day.isoformat(), "amount": v} for day, v in known],
    }
    if replaces is not None:
        _check_same_bill(data, (options, changed), (replaces, end.last_day), held)
    return changed


def _check_same_bill(
    data: TariffData,
    settings: tuple[Mapping[str, Any], Mapping[str, Any]],
    moved: tuple[date, date],
    others: Mapping[date, Any],
) -> None:
    """Refuse a last day that belongs to another bill than the one it was given for."""
    before, after = settings
    was, now = moved
    early = now < bounds_on(data, before, was)[0]
    late = any(was < day <= now for day in others) or bounds_on(data, after, now)[0] > was
    if early or late:
        raise BillEndRefused(OUTSIDE)


def without_end(options: Mapping[str, Any], last_day: date) -> dict[str, Any]:
    """The settings with a saved last day taken out, so that bill is estimated again."""
    held = [e for e in options.get(CONF_BILL_ENDS, ()) if e["last_day"] != last_day.isoformat()]
    if len(held) == len(options.get(CONF_BILL_ENDS, ())):
        raise BillEndRefused(NOT_SAVED)
    kept = {key: value for key, value in options.items() if key != CONF_BILL_ENDS}
    return {**kept, CONF_BILL_ENDS: held} if held else kept


def against_meters(bill: RevisedBill | None, billed: float | None) -> dict[str, Any]:
    """A bill's total less what the meters priced, or None where either is not known in full."""
    whole = bill is not None and bill.coverage >= WHOLE_BILL and not bill.unpriced
    if bill is None or not whole or billed is None:
        return {"difference": None, "difference_percent": None}
    metered = round(bill.total, 2)
    gap, percent = difference(Decimal(str(billed)), metered)
    return {
        "difference": float(gap), "difference_percent": None if percent is None else float(percent),
    }


def priced_to(
    coordinator: TariffCoordinator, options: Mapping[str, Any], end: BillEnd
) -> dict[str, Any]:
    """The bill that ends on a last day, as the meters price it under *options*."""
    data, accountant = coordinator.data, coordinator.accountant
    first, last = bounds_on(data, options, end.last_day)
    bill = None
    if accountant is not None:
        bill = bill_through(accountant.store.history, data, options, end.last_day)
    held = bill is not None and bill.coverage > 0
    billed = end.saved()["amount"]
    return {
        "start": first.isoformat(),
        "end": last.isoformat(),
        "days": (last - first).days + 1,
        "total": round(float(bill.total), 2) if bill is not None and held else None,
        "coverage": 0.0 if bill is None else round(bill.coverage, 3),
        "whole": bill is not None and bill.coverage >= WHOLE_BILL,
        "waiting": 0 if bill is None else half_hours_of(bill.unpriced),
        "billed": billed,
        **against_meters(bill, billed),
    }


async def async_preview_end(
    coordinator: TariffCoordinator, end: BillEnd, replaces: date | None
) -> dict[str, Any]:
    """What the bill would be with this last day. Nothing is saved."""
    options = with_end(coordinator.data, coordinator.fuel.options, end, replaces)
    return await coordinator.hass.async_add_executor_job(priced_to, coordinator, options, end)


async def async_save_end(
    coordinator: TariffCoordinator, end: BillEnd, replaces: date | None
) -> dict[str, Any]:
    """Save a last day and price every bill again. Returns the bill it ends."""
    options = with_end(coordinator.data, coordinator.fuel.options, end, replaces)
    await _async_store(coordinator, options)
    return await coordinator.hass.async_add_executor_job(priced_to, coordinator, options, end)


async def async_remove_end(coordinator: TariffCoordinator, last_day: date) -> None:
    """Forget a saved last day, so that bill is estimated again."""
    await _async_store(coordinator, without_end(coordinator.fuel.options, last_day))


async def _async_store(coordinator: TariffCoordinator, options: Mapping[str, Any]) -> None:
    coordinator.fuel.async_update(coordinator.hass, options)
    await coordinator.async_bill_dates_changed()


def asks_for(options: Mapping[str, Any], ends: list[date]) -> date | None:
    """The last bill, by its estimated last day, when the household should be asked if it has come.

    *ends* is the last day of each earlier bill, the newest last. Only a household that gave the
    last day of one of the two bills before is asked, so nobody with fixed dates ever is, and
    leaving two bills in a row stops the question.
    """
    saved = saved_ends(options)
    if not ends or ends[-1] in saved:
        return None
    return ends[-1] if any(end in saved for end in ends[-3:-1]) else None
