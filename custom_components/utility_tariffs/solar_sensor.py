"""Sensors for the solar energy that is expected to be to spare, and what to do with it.

They are made once the Energy dashboard has a solar forecast (`solar_forecast.py`). Until enough
days of use are recorded they are unknown, since what is to spare depends on what the home takes.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
)
from homeassistant.const import UnitOfEnergy, UnitOfPower
from homeassistant.util import dt as dt_util

from .entity import AddEntities, TariffEntity
from .solar_forecast import solar_of
from .solar_surplus import (
    LEAST_KWH,
    HalfHour,
    Stretch,
    Worth,
    best_stretch,
    on_day,
    spare,
    worth_of,
)

if TYPE_CHECKING:
    from .coordinator import TariffCoordinator

NONE, LOW, HIGH = "none", "low", "high"
HIGH_KW = 1.0  # enough to run most things a home would move
USE_NOW, USE_LATER, SELL = "use_now", "use_later", "sell"
ADVICE = [USE_NOW, USE_LATER, SELL, NONE]
_HOURS = 2  # half hours in one


@dataclass(frozen=True)
class Outlook:
    """What is to spare from now to the end of tomorrow."""

    rows: Sequence[HalfHour]
    today: Sequence[HalfHour]
    tomorrow: Sequence[HalfHour]
    worth: Worth | None

    @property
    def now_kwh(self) -> float:
        return self.rows[0].spare

    @property
    def next(self) -> Stretch | None:
        """The best stretch of what is left of today, else of tomorrow."""
        return best_stretch(self.today) or best_stretch(self.tomorrow)


def outlook_of(coordinator: TariffCoordinator) -> Outlook | None:
    """None without a forecast, or with too few days recorded to know the home's own use."""
    return coordinator.once("solar_outlook", lambda: _outlook(coordinator))


def _outlook(coordinator: TariffCoordinator) -> Outlook | None:
    rows = solar_of(coordinator).ahead()
    if not rows:
        return None
    zone = coordinator.data.definition.timezone
    today = dt_util.now().astimezone(zone).date()
    return Outlook(
        rows, on_day(rows, today, zone), on_day(rows, today + timedelta(days=1), zone),
        worth_of(rows, coordinator.data.slots),
    )


def level_of(outlook: Outlook) -> str:
    if outlook.now_kwh < LEAST_KWH:
        return NONE
    return HIGH if outlook.now_kwh * _HOURS >= HIGH_KW else LOW


def advice_of(outlook: Outlook) -> str:
    """Use what is to spare where that saves more than selling it pays, else sell it."""
    if outlook.next is None or outlook.worth is None:
        return NONE
    if not outlook.worth.use_it:
        return SELL
    return USE_NOW if outlook.now_kwh >= LEAST_KWH else USE_LATER


@dataclass(frozen=True, kw_only=True)
class SolarSensorDescription(SensorEntityDescription):
    value: Callable[[Outlook], str | float | datetime | None]


def _start(outlook: Outlook) -> datetime | None:
    return None if outlook.next is None else outlook.next.start


def _end(outlook: Outlook) -> datetime | None:
    return None if outlook.next is None else outlook.next.end


def _energy(key: str, value: Callable[[Outlook], float]) -> SolarSensorDescription:
    return SolarSensorDescription(
        key=key, translation_key=key, value=value,
        device_class=SensorDeviceClass.ENERGY,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        suggested_display_precision=1,
    )


LEFT_TODAY = "solar_surplus_left_today"
ADVICE_KEY = "solar_surplus_advice"
SOLAR_SENSORS = (
    _energy(LEFT_TODAY, lambda outlook: spare(outlook.today)),
    _energy("solar_surplus_tomorrow", lambda outlook: spare(outlook.tomorrow)),
    SolarSensorDescription(
        key="solar_surplus_now", translation_key="solar_surplus_now",
        value=lambda outlook: round(outlook.now_kwh * _HOURS, 2),
        device_class=SensorDeviceClass.POWER,
        native_unit_of_measurement=UnitOfPower.KILO_WATT,
        suggested_display_precision=1,
    ),
    SolarSensorDescription(
        key="solar_surplus_start", translation_key="solar_surplus_start", value=_start,
        device_class=SensorDeviceClass.TIMESTAMP,
    ),
    SolarSensorDescription(
        key="solar_surplus_end", translation_key="solar_surplus_end", value=_end,
        device_class=SensorDeviceClass.TIMESTAMP,
    ),
    SolarSensorDescription(
        key="solar_surplus_level", translation_key="solar_surplus_level", value=level_of,
        device_class=SensorDeviceClass.ENUM, options=[NONE, LOW, HIGH],
    ),
    SolarSensorDescription(
        key=ADVICE_KEY, translation_key=ADVICE_KEY, value=advice_of,
        device_class=SensorDeviceClass.ENUM, options=ADVICE,
    ),
)
SOLAR_KEYS = tuple(description.key for description in SOLAR_SENSORS)


class SolarSensor(TariffEntity, SensorEntity):
    """One figure of the solar energy to spare."""

    entity_description: SolarSensorDescription
    _unrecorded_attributes = frozenset({"forecast"})

    def __init__(self, coordinator: TariffCoordinator, description: SolarSensorDescription) -> None:
        super().__init__(coordinator, description.key)
        self.entity_description = description

    @property
    def native_value(self) -> str | float | datetime | None:
        outlook = outlook_of(self.coordinator)
        return None if outlook is None else self.entity_description.value(outlook)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """The half hours ahead on today's figure, and what a kWh is worth on the advice."""
        outlook = outlook_of(self.coordinator)
        if outlook is None:
            return None
        if self.entity_description.key == LEFT_TODAY:
            return {"forecast": rows_of(outlook.rows)}
        if self.entity_description.key == ADVICE_KEY and outlook.worth is not None:
            return worth_row(outlook.worth)
        return None


def rows_of(rows: Sequence[HalfHour]) -> list[dict[str, Any]]:
    return [
        {
            "start": dt_util.as_local(row.start).isoformat(),
            "solar_kwh": round(row.solar, 3),
            "used_kwh": round(row.used, 3),
            "spare_kwh": round(row.spare, 3),
        }
        for row in rows
    ]


def worth_row(worth: Worth) -> dict[str, float]:
    """What a kWh to spare is worth sold, and what the cheapest one to buy costs."""
    return {
        "sold_for": round(worth.sold, 5),
        "cheapest_to_buy": round(worth.bought, 5),
        "gain_per_kwh_used": round(worth.gain, 5),
    }


def async_setup_solar_sensors(coordinator: TariffCoordinator, add: AddEntities) -> None:
    """Make the sensors once the Energy dashboard has a forecast, which may be after a restart."""
    solar_of(coordinator).async_when_found(
        lambda: add(SolarSensor(coordinator, description) for description in SOLAR_SENSORS)
    )
