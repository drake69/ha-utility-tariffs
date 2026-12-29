"""The peak demand entities, for a plan with a charge set by the highest power drawn."""

from __future__ import annotations

from collections.abc import Mapping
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

from .const import CONF_PEAK_LIMIT, DOMAIN, MAX_PEAK_LIMIT
from .entity import TariffEntity
from .peak import PEAK_KEYS, PeakNow, limit_of, peak_now, watches_peaks

if TYPE_CHECKING:
    from .coordinator import TariffCoordinator
    from .entity import AddEntities

REFRESH = timedelta(minutes=1)


def add_peak_entity(coordinator: TariffCoordinator, add: AddEntities, platform: str) -> None:
    """Add the peak entity of *platform*, or remove one left from a plan that had the charge."""
    if watches_peaks(coordinator):
        add([_ENTITIES[platform](coordinator)])
        return
    registry = er.async_get(coordinator.hass)
    unique_id = f"{coordinator.fuel.key}_{PEAK_KEYS[platform]}"
    entity_id = registry.async_get_entity_id(platform, DOMAIN, unique_id)
    if entity_id is not None:
        registry.async_remove(entity_id)


def _kw(value: Decimal | None) -> float | None:
    return None if value is None else round(float(value), 2)


class _PeakEntity(TariffEntity):
    """Read again every minute, because the interval moves on when no energy is booked."""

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

    _attr_translation_key = PEAK_KEYS["binary_sensor"]
    _attr_device_class = BinarySensorDeviceClass.PROBLEM
    _unrecorded_attributes = frozenset({
        "heading_for_kw", "stay_under_kw", "raises_bill_above_kw", "extra_cost", "counts_now",
        "interval_start", "interval_end",
    })

    def __init__(self, coordinator: TariffCoordinator) -> None:
        super().__init__(coordinator, PEAK_KEYS["binary_sensor"])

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
            "extra_cost": round(float(watch.extra_cost), 2),
            "currency": self.coordinator.data.definition.currency,
            "counts_now": watch.counting,
            "interval_start": watch.interval_start.isoformat(),
            "interval_end": watch.interval_end.isoformat(),
        }


class PeakDemandSensor(_PeakEntity, SensorEntity):
    """The power the peak charge of this bill period is set by so far."""

    _attr_translation_key = PEAK_KEYS["sensor"]
    _attr_device_class = SensorDeviceClass.POWER
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_native_unit_of_measurement = UnitOfPower.KILO_WATT
    _attr_suggested_display_precision = 2

    def __init__(self, coordinator: TariffCoordinator) -> None:
        super().__init__(coordinator, PEAK_KEYS["sensor"])

    @property
    def native_value(self) -> float | None:
        found = self._now()
        return None if found is None else _kw(found.watch.peak_kw)

    @property
    def extra_state_attributes(self) -> Mapping[str, Any] | None:
        found = self._now()
        return None if found is None else {"peaks_kw": [_kw(p) for p in found.watch.peaks_kw]}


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

    def __init__(self, coordinator: TariffCoordinator) -> None:
        super().__init__(coordinator, CONF_PEAK_LIMIT)

    @property
    def native_value(self) -> float:
        return float(limit_of(self.coordinator.fuel.options))

    async def async_set_native_value(self, value: float) -> None:
        fuel = self.coordinator.fuel
        fuel.async_update(self.hass, {**fuel.data, CONF_PEAK_LIMIT: value})
        self.coordinator.async_update_listeners()


_ENTITIES = {
    "binary_sensor": PeakDemandWarning,
    "sensor": PeakDemandSensor,
    "number": PeakLimitNumber,
}
