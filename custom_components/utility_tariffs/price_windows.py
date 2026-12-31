"""Hours a supplier announced at another price than the plan says: free, cheaper or dearer.

The household or an automation states each one with the action `set_price_window`. It is kept in the
tariff's settings (`price_windows`) and the library does the maths: `OneOffPrice` on every bill
(`bill_period.plan_rules`) and on every price curve (`windowed`). A home on a network plan and a
supply plan has the offer from its supplier, so `windows_of` says what each plan is to charge.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import replace
from datetime import date, datetime
from decimal import Decimal
from typing import TYPE_CHECKING, Any

from homeassistant.util import dt as dt_util
from utility_tariffs_lib.tariff import (
    ONE_OFF,
    OneOffPrice,
    PriceSeries,
    PriceSlot,
    Revision,
    curve_with_one_offs,
    marginal_prices,
    price_timeline,
    refuse_overlap,
)

from .const import CONF_PRICE_WINDOWS, PART_NETWORK, PART_SUPPLY

if TYPE_CHECKING:
    from .coordinator import TariffCoordinator, TariffData

type Timeline = Callable[[Sequence[Revision]], Sequence[PriceSlot]]

MAX_WINDOWS = 1000  # more than two a day for the year of history that is held
MAX_SHOWN = 6  # on the dashboard
HALF_HOUR = 30
ENERGY = "energy"
OVERLAP = "price_window_overlap"
ORDER = "end_before_start"
HALF_HOURS = "price_window_half_hours"
NAME_TAKEN = "price_window_name"
NOT_SAVED = "price_window_not_saved"


class PriceWindowRefused(ValueError):
    """A window that cannot be saved. `key` names the reason, as `strings.json` words it."""

    def __init__(self, key: str) -> None:
        super().__init__(key)
        self.key = key


def saved_windows(options: Mapping[str, Any]) -> list[OneOffPrice]:
    """Every window saved, the oldest first."""
    return [_loaded(row) for row in options.get(CONF_PRICE_WINDOWS, ())]


def _loaded(row: Mapping[str, Any]) -> OneOffPrice:
    price = row["price"]
    return OneOffPrice(
        datetime.fromisoformat(row["start"]), datetime.fromisoformat(row["end"]), row["name"],
        Decimal(row["percent_off"]), None if price is None else Decimal(price), row["covers"],
    )


def _saved(window: OneOffPrice) -> dict[str, Any]:
    return {
        "start": window.start.isoformat(),
        "end": window.end.isoformat(),
        "name": window.name,
        "percent_off": str(window.percent_off),
        "price": None if window.price is None else str(window.price),
        "covers": window.covers,
    }


def window_row(window: OneOffPrice) -> dict[str, Any]:
    """A window as an action or the dashboard shows it, in Home Assistant's time zone."""
    return {
        "start": dt_util.as_local(window.start).isoformat(),
        "end": dt_util.as_local(window.end).isoformat(),
        "name": window.name,
        "percent_off": None if window.price is not None else float(window.percent_off),
        "price": None if window.price is None else float(window.price),
        "covers": window.covers,
    }


def rows_ahead(coordinator: TariffCoordinator, now: datetime) -> list[dict[str, Any]]:
    """The windows under way or to come, for the dashboard."""
    held = saved_windows(coordinator.fuel.options)
    return [window_row(window) for window in held if window.end > now][:MAX_SHOWN]


def windows_mark(options: Mapping[str, Any]) -> tuple[Any, ...]:
    """The windows saved, to tell when a bill priced before has other prices now."""
    return tuple(tuple(row.values()) for row in options.get(CONF_PRICE_WINDOWS, ()))


def windows_of(options: Mapping[str, Any], part: str = "") -> list[OneOffPrice]:
    """What the windows change on one plan: the only one, or the *part* of a pair it is.

    An offer on the energy leaves the network plan as it is. A set price is for both plans
    together, so the supply plan charges it and the network plan nothing. A percentage comes off
    each."""
    windows = saved_windows(options)
    if part != PART_NETWORK:
        return windows
    return [
        window if window.price is None else replace(window, price=None, percent_off=Decimal(100))
        for window in windows if window.covers != ENERGY
    ]


def timeline_over(
    span: tuple[datetime, datetime], runs: Mapping[str, Sequence[PriceSeries]],
    is_holiday: Callable[[date], bool],
) -> Timeline:
    """The prices a list of revisions gives over *span*."""
    return lambda revisions: price_timeline(revisions, *span, runs, is_holiday)


def windowed(
    timeline: Timeline,
    revisions: Sequence[Revision],
    windows: Sequence[OneOffPrice],
) -> tuple[PriceSlot, ...]:
    """The prices *timeline* gives for *revisions*, with the windows over them."""
    return curve_with_one_offs(timeline(revisions), windows, timeline, revisions)


def usual(slots: Sequence[PriceSlot]) -> list[PriceSlot]:
    """The slots at the plan's own price, without the ones in a window."""
    return [slot for slot in slots if slot.source != ONE_OFF]


# --- Saving and removing ----------------------------------------------------------------------


def with_window(
    data: TariffData, options: Mapping[str, Any], window: OneOffPrice
) -> dict[str, Any]:
    """The settings with *window* saved. One with the same start is replaced, so an automation
    that states an offer twice changes nothing."""
    zone = data.definition.timezone
    edges = [edge.astimezone(zone) for edge in (window.start, window.end)]
    if any(edge.minute % HALF_HOUR or edge.second or edge.microsecond for edge in edges):
        raise PriceWindowRefused(HALF_HOURS)
    if window.name in _band_names(data):
        raise PriceWindowRefused(NAME_TAKEN)
    kept = [held for held in saved_windows(options) if held.start != window.start]
    every = sorted([*kept, window], key=lambda held: held.start)
    try:
        refuse_overlap(every)
    except ValueError as err:
        raise PriceWindowRefused(OVERLAP) from err
    return {**options, CONF_PRICE_WINDOWS: [_saved(held) for held in every[-MAX_WINDOWS:]]}


def _band_names(data: TariffData) -> set[str]:
    """The bands of the plan or plans followed. A window with one of these names would be added
    to that band's line of the bill."""
    plans = [data.definition, *([data.pair.definition] if data.pair else [])]
    return {band for plan in plans for band in marginal_prices(plan).import_prices}


def without_window(options: Mapping[str, Any], start: datetime) -> dict[str, Any]:
    """The settings with the window that starts at *start* taken out."""
    held = saved_windows(options)
    left = [_saved(window) for window in held if window.start != start]
    if len(left) == len(held):
        raise PriceWindowRefused(NOT_SAVED)
    kept = {key: value for key, value in options.items() if key != CONF_PRICE_WINDOWS}
    return {**kept, CONF_PRICE_WINDOWS: left} if left else kept


async def async_save_window(coordinator: TariffCoordinator, window: OneOffPrice) -> None:
    """Save a window and price everything it reaches again."""
    options = with_window(coordinator.data, coordinator.fuel.options, window)
    await _async_store(coordinator, options, window.start)


async def async_remove_window(coordinator: TariffCoordinator, start: datetime) -> None:
    """Forget the window that starts at *start*, so those hours cost what the plan says."""
    await _async_store(coordinator, without_window(coordinator.fuel.options, start), start)


async def _async_store(
    coordinator: TariffCoordinator, options: Mapping[str, Any], start: datetime
) -> None:
    """Only hours already gone have costs to put right. Those to come are priced as they pass."""
    coordinator.fuel.async_update(coordinator.hass, options)
    if start <= dt_util.utcnow():
        await coordinator.async_bill_dates_changed()
    else:
        await coordinator.async_refresh()


def around(
    windows: Sequence[OneOffPrice], now: datetime
) -> tuple[OneOffPrice | None, OneOffPrice | None]:
    """The window under way at *now*, and the next one that starts after it."""
    current = next((window for window in windows if window.holds(now)), None)
    return current, next((window for window in windows if window.start > now), None)


def windows_by_plan(coordinator: TariffCoordinator) -> list[list[OneOffPrice]]:
    """The windows of each plan followed: one plan, or the network plan then the supply plan."""
    parts = (PART_NETWORK, PART_SUPPLY) if coordinator.reader.supply_keys() else ("",)
    return [windows_of(coordinator.fuel.options, part) for part in parts]
