"""An estimate of the class of the days not announced yet, for a plan priced by day class.

The supplier announces a day's class the day before. For the calendars in `SOURCES` someone
publishes how likely each class is for the days after. It is an estimate: no price, bill or plan
comparison reads it, and a day that is announced is left out of it.

The sensor is off until someone turns it on, and only then is the publisher's file read.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import TYPE_CHECKING, Any

import aiohttp
from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.util import dt as dt_util

from .day_classes import BASE_CLASS, class_lists
from .entity import TariffEntity

if TYPE_CHECKING:
    from .coordinator import TariffCoordinator

_LOGGER = logging.getLogger(__name__)
_READ_EVERY = timedelta(hours=3)
_TIMEOUT = aiohttp.ClientTimeout(total=30)


@dataclass(frozen=True)
class Source:
    """Who publishes the chances for one calendar, and which field holds each class."""

    url: str
    credit: str  # what the publisher's licence asks to be shown
    fields: Mapping[str, str]


# By the name of the calendar, which is the first part of a day-class list's name.
SOURCES = {
    "tempo": Source(
        "https://open-dpe.fr/assets/tempo_days.json",
        "Forecast by Open DPE (open-dpe.fr), CC BY 4.0. An estimate, not the official colour.",
        {
            BASE_CLASS: "probability_bleu", "white": "probability_blanc",
            "red": "probability_rouge",
        },
    ),
}


@dataclass(frozen=True)
class DayChances:
    """How likely each class is on one day, from 0 to 1."""

    day: date
    chances: Mapping[str, float]

    @property
    def likely(self) -> str:
        return max(self.chances, key=lambda name: self.chances[name])


def source_of(coordinator: TariffCoordinator) -> Source | None:
    """Who forecasts the plan's day classes, if anyone does."""
    if coordinator.data.day_classes is None:
        return None
    calendars = {name.split("-", 1)[0] for name in class_lists(coordinator.data.definition)}
    return SOURCES.get(calendars.pop()) if len(calendars) == 1 else None


def chances_in(rows: Any, source: Source) -> list[DayChances]:
    """The days a publisher's file holds. Raises ValueError when it is not what it was."""
    try:
        found = [
            DayChances(
                date.fromisoformat(row["date"]),
                {name: float(row[key]) for name, key in source.fields.items()},
            )
            for row in rows
        ]
    except (KeyError, TypeError) as err:
        raise ValueError(f"a day has no {err}") from err
    if any(not 0 <= chance <= 1 for day in found for chance in day.chances.values()):
        raise ValueError("a chance is not between 0 and 1")
    return sorted(found, key=lambda day: day.day)


class DayClassForecastSensor(TariffEntity, SensorEntity):
    """The likely class of the first day that is not announced, with the days after it."""

    _attr_device_class = SensorDeviceClass.ENUM
    _attr_translation_key = "day_class_forecast"
    _attr_entity_registry_enabled_default = False
    _unrecorded_attributes = frozenset({"days"})

    def __init__(self, coordinator: TariffCoordinator, source: Source) -> None:
        super().__init__(coordinator, "day_class_forecast")
        self._source = source
        self._held: Sequence[DayChances] = ()
        self._attr_options = list(source.fields)
        self._attr_attribution = source.credit

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.async_on_remove(
            async_track_time_interval(self.hass, self._async_read, _READ_EVERY)
        )
        self._ask()

    @callback
    def _ask(self) -> None:
        self.coordinator.config_entry.async_create_background_task(
            self.hass, self._async_read(), "utility_tariffs day class forecast"
        )

    async def _async_read(self, _now: datetime | None = None) -> None:
        """Read the publisher's file. What was read before stands when that fails."""
        session = async_get_clientsession(self.hass)
        try:
            async with session.get(self._source.url, timeout=_TIMEOUT) as answer:
                answer.raise_for_status()
                self._held = chances_in(await answer.json(content_type=None), self._source)
        except (aiohttp.ClientError, TimeoutError, ValueError) as err:
            _LOGGER.debug("The day class forecast could not be read: %s", err)
            return
        self.async_write_ha_state()

    @property
    def _days(self) -> list[DayChances]:
        """The days forecast that are not announced yet."""
        classes = self.coordinator.data.day_classes
        today = dt_util.now().astimezone(self.coordinator.data.definition.timezone).date()
        announced = today + timedelta(days=1 if classes and classes.tomorrow is not None else 0)
        return [day for day in self._held if day.day > announced]

    @property
    def native_value(self) -> str | None:
        days = self._days
        return days[0].likely if days else None

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        days = self._days
        if not days:
            return None
        return {
            "date": days[0].day.isoformat(),
            "days": [
                {
                    "date": day.day.isoformat(), "class": day.likely,
                    "chances": {name: round(p * 100) for name, p in day.chances.items()},
                }
                for day in days
            ],
        }


def day_class_forecast_sensors(coordinator: TariffCoordinator) -> list[DayClassForecastSensor]:
    """One for a plan whose day classes someone forecasts, else none."""
    source = source_of(coordinator)
    return [] if source is None else [DayClassForecastSensor(coordinator, source)]
