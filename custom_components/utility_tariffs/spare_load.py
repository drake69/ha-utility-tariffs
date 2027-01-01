"""Says when a home pays for more power than it uses, on a plan that charges for each kW.

Such a plan charges for the connected load in the settings (`connected_load_kw`), used or not. The
highest power the home drew is set against it. The Energy dashboard's power sensor for the grid
says it best, because its statistics keep the highest reading of each hour. A home without one has
the highest half hour of its meter, which is an average: a kettle and an oven at once go higher for
some minutes. So more room is left then, and the answer says what it read.

Nothing is said from less than a season, and no kW is recommended: the saving is for one kW less.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any

from homeassistant.components.recorder.statistics import statistics_during_period
from homeassistant.const import UnitOfPower
from homeassistant.core import CALLBACK_TYPE, callback
from homeassistant.helpers.event import async_track_time_change
from homeassistant.helpers.recorder import get_instance
from homeassistant.helpers.start import async_at_started
from homeassistant.util import dt as dt_util
from utility_tariffs_lib.tariff import DateRange, SlotDay

from .const import CONF_CONNECTED_LOAD, CONF_MAX_METER_KW
from .insights import MONTH_DAYS, Saving, recorded_days
from .live_power import grid_power
from .rolling import cost_over
from .units import MAX_RISE_PER_HOUR

if TYPE_CHECKING:
    from .coordinator import TariffCoordinator

YEAR_DAYS = 365
SEASON_DAYS = 90  # fewer days than this can miss the heating or the cooling altogether
STEP_KW = 1.0  # the saving is given for this much less
# The load left after one step must still be this many times the highest power.
_ROOM = 1.1
_ROOM_AVERAGED = 1.5  # an average hides the short peaks a breaker sees


@dataclass(frozen=True)
class Highest:
    """The most the home drew from the grid, and how many days that was seen over."""

    kw: float
    days: int
    averaged: bool = False  # from the meter's half hours, not from a power sensor


class GridPeak:
    """Reads the highest power of the last year from the grid's power sensor, once a day."""

    def __init__(self, coordinator: TariffCoordinator) -> None:
        self._coordinator = coordinator
        self.found: Highest | None = None

    def async_start(self) -> CALLBACK_TYPE:
        """Read once Home Assistant has started, and then each night."""
        hass, entry = self._coordinator.hass, self._coordinator.config_entry

        @callback
        def ask(_now: object) -> None:
            entry.async_create_background_task(
                hass, self.async_read(), "utility_tariffs highest power"
            )

        stops: tuple[Callable[[], None], ...] = (
            async_at_started(hass, ask),
            async_track_time_change(hass, ask, hour=1, minute=20, second=0),
        )

        @callback
        def stop() -> None:
            for end in stops:
                end()

        return stop

    async def async_read(self) -> None:
        hass = self._coordinator.hass
        if not {"energy", "recorder"} <= hass.config.components:
            return
        sensor = await grid_power(hass, self._coordinator)
        rows: Iterable[Mapping[str, Any]] = ()
        if sensor is not None:
            now = dt_util.utcnow()
            read = await get_instance(hass).async_add_executor_job(
                statistics_during_period, hass, now - timedelta(days=YEAR_DAYS), now, {sensor},
                "day", {"power": UnitOfPower.KILO_WATT}, {"max"},
            )
            rows = read.get(sensor, ())
        most = _most_kw(self._coordinator)
        seen = [kw for row in rows if (kw := row.get("max")) is not None and kw <= most]
        found = Highest(max(seen), len(seen)) if seen else None
        if found != self.found:
            self.found = found
            self._coordinator.async_update_listeners()


def _most_kw(coordinator: TariffCoordinator) -> float:
    """A reading above this is a fault in the sensor and not use."""
    return float(coordinator.fuel.options.get(CONF_MAX_METER_KW, MAX_RISE_PER_HOUR["kWh"]))


def grid_peak_of(coordinator: TariffCoordinator) -> GridPeak:
    return coordinator.held("grid_peak", lambda: GridPeak(coordinator))


def metered_highest(days: Iterable[SlotDay]) -> Highest | None:
    """The highest average power of any slot of the meter's, over the days it recorded."""
    kept = recorded_days(days)
    if not kept:
        return None
    return Highest(
        max(max(day.flows["import"]) * 3600 / day.slot_seconds for day in kept), len(kept), True
    )


def has_room(load: float, highest: Highest) -> bool:
    """Whether one step less would still leave room above the highest power."""
    room = _ROOM_AVERAGED if highest.averaged else _ROOM
    return highest.days >= SEASON_DAYS and load - STEP_KW >= highest.kw * room


def spare_load(coordinator: TariffCoordinator, now: datetime) -> Saving | None:
    """What one kW less of connected load is worth, or None when the home needs what it pays for,
    the plan does not charge for it, or too little is recorded."""
    accountant, data = coordinator.accountant, coordinator.data
    options = coordinator.fuel.options
    load = float(options.get(CONF_CONNECTED_LOAD) or 0)
    if accountant is None or load <= STEP_KW:
        return None
    yesterday = now.astimezone(data.definition.timezone).date() - timedelta(days=1)
    history = accountant.store.history
    highest = grid_peak_of(coordinator).found
    if highest is None or highest.days < SEASON_DAYS:
        year = DateRange.last(YEAR_DAYS, yesterday)
        highest = metered_highest(history.between(year.first, year.through))
    if highest is None or not has_room(load, highest):
        return None
    month = DateRange.last(MONTH_DAYS, yesterday)
    paid = cost_over(history, data, options, month)
    less = cost_over(history, data, {**options, CONF_CONNECTED_LOAD: load - STEP_KW}, month)
    if paid is None or less is None:
        return None
    return Saving("spare_load", float(paid.total - less.total), {
        "load_kw": load, "highest_kw": round(highest.kw, 1), "days": highest.days,
        "per_kw": STEP_KW, "averaged": highest.averaged,
    })
