"""The monthly peak the electricity meter measured itself, for a charge on the average of months.

A smart meter that averages quarter hours sees a short peak the half-hour history smooths, and it
is what the network bills. Some meters publish the peak of the month so far, and this keeps the
highest one of each month. The library takes the higher of that and the recorded half hours.

The meter starts again at midnight on the first, and its sensor can hold the old month's peak for a
moment after. So nothing read in the first hour of a month counts. The peak of that hour is still
on the meter in the next one.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Iterable, Mapping
from datetime import date, datetime, timedelta, timezone, tzinfo
from decimal import Decimal
from typing import TYPE_CHECKING, Any

from homeassistant.components.recorder.statistics import statistics_during_period
from homeassistant.const import ATTR_UNIT_OF_MEASUREMENT, UnitOfPower
from homeassistant.core import callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.recorder import get_instance
from homeassistant.util import dt as dt_util
from homeassistant.util.unit_conversion import PowerConverter

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant, State

    from .coordinator import TariffCoordinator
    from .energy_store import EnergyStore

POLL = timedelta(minutes=1)
# A bill of a year ago reads the peaks of the year before it.
MONTHS_KEPT = 25
_PLACES = 3
# The sensors known to hold the peak of the month so far: the integration and its name for it.
_KNOWN = {("dsmr", "maximum_demand_current_month"), ("homewizard", "monthly_power_peak_w")}


def known_peak_sensor(hass: HomeAssistant) -> str | None:
    """The one enabled sensor known to give the meter's monthly peak, to suggest it."""
    found = [
        entry.entity_id
        for entry in er.async_get(hass).entities.values()
        if (entry.platform, entry.translation_key) in _KNOWN and entry.disabled_by is None
    ]
    return found[0] if len(found) == 1 else None


def month_of(moment: datetime, tz: tzinfo) -> date | None:
    """The first day of the month a reading at *moment* is about, None in its first hour."""
    local = moment.astimezone(tz)
    if local.day == 1 and local.hour == 0:
        return None
    return local.date().replace(day=1)


def _kw_of(state: State | None) -> float | None:
    """The power a sensor shows in kW, or None when it shows none."""
    if state is None:
        return None
    try:
        value = float(state.state)
        return PowerConverter.convert(
            value, state.attributes.get(ATTR_UNIT_OF_MEASUREMENT), UnitOfPower.KILO_WATT
        )
    except (ValueError, HomeAssistantError):
        return None


class PeakMeter:
    """Follows the sensor of the meter's own monthly peak and keeps the peak of each month."""

    def __init__(
        self, coordinator: TariffCoordinator, store: EnergyStore, entity: str, max_kw: float
    ) -> None:
        self._coordinator = coordinator
        self._hass = coordinator.hass
        self._store = store
        self._entity = entity
        self._max_kw = max_kw

    def async_start(self) -> Callable[[], None]:
        """Use the saved peaks, read the sensor and start the minute timer. The energy history
        has been read before this."""
        if self._store.peak_meter != self._entity:  # another sensor's peaks are not this meter's
            self._store.peak_meter = self._entity
            self._store.month_peaks = {}
        self._coordinator.set_month_peaks(self._store.month_peaks)
        self._read()

        @callback
        def tick(_now: datetime) -> None:
            if self._read():
                self._coordinator.async_update_listeners()

        return async_track_time_interval(self._hass, tick, POLL)

    async def async_fill(self) -> None:
        """Read the peaks of earlier months from the sensor's statistics, if it has any."""
        if "recorder" not in self._hass.config.components:
            return
        end = dt_util.utcnow().replace(minute=0, second=0, microsecond=0)
        rows = await get_instance(self._hass).async_add_executor_job(
            statistics_during_period, self._hass, end - timedelta(days=31 * MONTHS_KEPT), end,
            {self._entity}, "hour", {"power": UnitOfPower.KILO_WATT}, {"max"},
        )
        self._keep(_rows(rows.get(self._entity, ())))

    def _read(self) -> bool:
        """Take the reading there is now. It counts for the month it was reported in, so one that
        is out of date never becomes the peak of a new month."""
        state = self._hass.states.get(self._entity)
        kw = _kw_of(state)
        return state is not None and kw is not None and self._keep([(state.last_reported, kw)])

    def _keep(self, readings: Iterable[tuple[datetime, float]]) -> bool:
        """Raise the peak of each month to its highest reading. Says whether any changed."""
        held = dict(self._store.month_peaks)
        for moment, kw in readings:
            month = month_of(moment, self._store.history.tz)
            if month is None or not math.isfinite(kw) or not 0 < kw <= self._max_kw:
                continue
            held[month] = max(held.get(month, Decimal(0)), Decimal(str(round(kw, _PLACES))))
        held = dict(sorted(held.items())[-MONTHS_KEPT:])
        if held == self._store.month_peaks:
            return False
        self._store.month_peaks = held
        self._store.schedule_save()
        self._coordinator.set_month_peaks(held)
        return True


def _rows(rows: Iterable[Mapping[str, Any]]) -> list[tuple[datetime, float]]:
    return [
        (datetime.fromtimestamp(row["start"], timezone.utc), row["max"])
        for row in rows
        if row.get("max") is not None
    ]
