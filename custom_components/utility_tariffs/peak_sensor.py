"""The peak demand entities, for a plan with a charge set by the highest power drawn."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from datetime import timedelta
from decimal import Decimal
from typing import TYPE_CHECKING, Any

from homeassistant.components.binary_sensor import (  # type: ignore[attr-defined]
    BinarySensorDeviceClass,  # the `const` module it lives in is missing from older Home Assistant
    BinarySensorEntity,
)
from homeassistant.components.number import NumberDeviceClass, NumberEntity, NumberMode
from homeassistant.components.sensor import SensorDeviceClass, SensorEntity, SensorStateClass
from homeassistant.const import EntityCategory, UnitOfPower
from homeassistant.core import callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.event import async_track_time_interval

from .const import CONF_PEAK_LIMIT, CONF_PEAK_METER, DOMAIN, MAX_PEAK_LIMIT
from .entity import TariffEntity
from .peak import (
    PeakNow,
    highest_this_month,
    highest_today,
    limit_of,
    measured_this_month,
    peak_now,
    watches_peaks,
)

if TYPE_CHECKING:
    from homeassistant.helpers.entity import Entity
    from utility_tariffs_lib.tariff import PeakInterval

    from .coordinator import TariffCoordinator
    from .entity import AddEntities

REFRESH = timedelta(minutes=1)


def add_peak_entities(coordinator: TariffCoordinator, add: AddEntities, platform: str) -> None:
    """Add the peak entities of *platform*, or remove those left from a plan with the charge."""
    if watches_peaks(coordinator):
        add(kind(coordinator, key) for key, kind in _ENTITIES[platform].items())
        return
    registry = er.async_get(coordinator.hass)
    for key in _ENTITIES[platform]:
        unique_id = f"{coordinator.fuel.key}_{key}"
        entity_id = registry.async_get_entity_id(platform, DOMAIN, unique_id)
        if entity_id is not None:
            registry.async_remove(entity_id)


def _kw(value: Decimal | None) -> float | None:
    return None if value is None else round(float(value), 2)


class _PeakEntity(TariffEntity):
    """Read again every minute, because the interval moves on when no energy is booked."""

    def __init__(self, coordinator: TariffCoordinator, key: str) -> None:
        super().__init__(coordinator, key)
        self._attr_translation_key = key

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()

        @callback
        def refresh(_now: object) -> None:
            self.async_write_ha_state()

        self.async_on_remove(async_track_time_interval(self.hass, refresh, REFRESH))

    def _now(self) -> PeakNow | None:
        return peak_now(self.coordinator)


class PeakDemandWarning(_PeakEntity, BinarySensorEntity):
    """On while the half hour or hour in progress is heading for a peak that raises the bill."""

    _attr_device_class = BinarySensorDeviceClass.PROBLEM
    _unrecorded_attributes = frozenset({
        "heading_for_kw", "stay_under_kw", "raises_bill_above_kw", "extra_cost",
        "extra_cost_this_bill", "counts_now",
        "interval_start", "interval_end",
    })

    @property
    def is_on(self) -> bool | None:
        found = self._now()
        return None if found is None else found.warns

    @property
    def extra_state_attributes(self) -> Mapping[str, Any] | None:
        found = self._now()
        if found is None:
            return None
        watch = found.watch
        return {
            "heading_for_kw": _kw(watch.heading_kw),
            "stay_under_kw": _kw(found.stay_under_kw),
            "raises_bill_above_kw": _kw(watch.free_kw),
            "extra_cost": round(float(found.extra_cost), 2),
            "extra_cost_this_bill": round(float(watch.extra_cost), 2),
            "currency": self.coordinator.data.definition.currency,
            "counts_now": watch.counting,
            "interval_start": watch.interval_start.isoformat(),
            "interval_end": watch.interval_end.isoformat(),
        }


class _PeakPower(_PeakEntity, SensorEntity):
    """A power in kW."""

    _attr_device_class = SensorDeviceClass.POWER
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_native_unit_of_measurement = UnitOfPower.KILO_WATT
    _attr_suggested_display_precision = 2


class PeakDemandSensor(_PeakPower):
    """The power the peak charge of this bill period is set by so far."""

    @property
    def native_value(self) -> float | None:
        found = self._now()
        return None if found is None else _kw(found.watch.peak_kw)

    @property
    def extra_state_attributes(self) -> Mapping[str, Any] | None:
        found = self._now()
        return None if found is None else {"peaks_kw": [_kw(p) for p in found.watch.peaks_kw]}


def _when(interval: PeakInterval | None) -> dict[str, Any]:
    """The energy and the times of the busiest interval. None of them when it used nothing."""
    if interval is None or not interval.kw:
        return {"energy_kwh": None, "start": None, "end": None}
    return {
        "energy_kwh": round(float(interval.kwh), 3),
        "start": interval.start.isoformat(),
        "end": interval.end.isoformat(),
    }


class PeakTodaySensor(_PeakPower):
    """The highest power drawn today."""

    @property
    def native_value(self) -> float | None:
        found = highest_today(self.coordinator)
        return None if found is None else _kw(found.kw)

    @property
    def extra_state_attributes(self) -> Mapping[str, Any]:
        return _when(highest_today(self.coordinator))


class PeakMonthSensor(_PeakPower):
    """The highest power drawn this month: the meter's own figure where it is higher."""

    @property
    def native_value(self) -> float | None:
        found = highest_this_month(self.coordinator)
        measured = measured_this_month(self.coordinator)
        known = [kw for kw in (found.kw if found else None, measured) if kw is not None]
        return _kw(max(known, default=None))

    @property
    def extra_state_attributes(self) -> Mapping[str, Any]:
        found = highest_this_month(self.coordinator)
        shown = {**_when(found), "recorded_kw": _kw(found.kw if found else None)}
        if self.coordinator.fuel.options.get(CONF_PEAK_METER):
            shown["meter_kw"] = _kw(measured_this_month(self.coordinator))
        return shown


class PeakLimitNumber(TariffEntity, NumberEntity):
    """The peak the household accepts. The warning stays off below it."""

    _attr_translation_key = CONF_PEAK_LIMIT
    _attr_entity_category = EntityCategory.CONFIG
    _attr_device_class = NumberDeviceClass.POWER
    _attr_mode = NumberMode.BOX
    _attr_native_min_value = 0
    _attr_native_max_value = MAX_PEAK_LIMIT
    _attr_native_step = 0.1
    _attr_native_unit_of_measurement = UnitOfPower.KILO_WATT

    @property
    def native_value(self) -> float:
        return float(limit_of(self.coordinator.fuel.options))

    async def async_set_native_value(self, value: float) -> None:
        fuel = self.coordinator.fuel
        fuel.async_update(self.hass, {**fuel.data, CONF_PEAK_LIMIT: value})
        self.coordinator.async_update_listeners()


# The peak entities of each platform, by key. A key is also the translation key.
_ENTITIES: dict[str, dict[str, Callable[[TariffCoordinator, str], Entity]]] = {
    "binary_sensor": {"peak_demand_warning": PeakDemandWarning},
    "sensor": {
        "peak_demand": PeakDemandSensor,
        "peak_demand_today": PeakTodaySensor,
        "peak_demand_month": PeakMonthSensor,
    },
    "number": {CONF_PEAK_LIMIT: PeakLimitNumber},
}
