"""Sensors for what each device cost: today, on this bill and the last time it ran.

There are three for each device shown on the dashboard's card. They are off until someone turns
them on, as a home can have dozens of devices. The figures are the card's own (`device_book`), read
again every ten minutes, and nothing is worked out while they are all off.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from typing import TYPE_CHECKING, Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.core import callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.event import async_call_later, async_track_time_change
from utility_tariffs_lib.tariff.slots import local_midnight

from .device_book import BILL, TODAY, device_costs, device_runs
from .device_prefs import Device, DeviceList
from .device_runs import Run
from .entity import AddEntities, TariffEntity

if TYPE_CHECKING:
    from .coordinator import TariffCoordinator

LAST_RUN = "last_run"
_SETTLE_SECONDS = 2  # sensors turned on together are read together


@dataclass
class DeviceFigures:
    """What the sensors show, by the device."""

    costs: dict[str, dict[str, dict[str, Any]]] = field(default_factory=dict)  # by the range
    first: dict[str, datetime] = field(default_factory=dict)  # when each range began
    runs: dict[str, list[Run]] = field(default_factory=dict)


class DeviceSensors:
    """Makes the sensors as devices come and go, and reads what the ones turned on show."""

    def __init__(self, coordinator: TariffCoordinator, add: AddEntities) -> None:
        self.coordinator = coordinator
        self.figures = DeviceFigures()
        self.on: set[DeviceSensor] = set()
        self.shown: set[str] = set()
        self._add = add
        self._names: dict[str, str] = {}
        self._one_at_a_time = asyncio.Lock()
        self._waiting: Callable[[], None] | None = None

    @callback
    def async_start(self) -> Callable[[], None]:
        """Read now, and then every ten minutes, a little after the statistics are written."""
        self.async_ask()
        stop = async_track_time_change(
            self.coordinator.hass, self.async_ask, minute=range(0, 60, 10), second=30
        )

        @callback
        def ended() -> None:
            stop()
            if self._waiting is not None:
                self._waiting()

        return ended

    @callback
    def async_ask(self, _now: datetime | None = None) -> None:
        """Read in a moment, once for all who ask until then."""
        if self._waiting is None:
            self._waiting = async_call_later(self.coordinator.hass, _SETTLE_SECONDS, self._begin)

    @callback
    def _begin(self, _now: datetime) -> None:
        self._waiting = None
        self.coordinator.config_entry.async_create_background_task(
            self.coordinator.hass, self._async_turn(), "utility_tariffs device sensors"
        )

    async def _async_turn(self) -> None:
        async with self._one_at_a_time:
            await self.async_refresh()

    async def async_refresh(self) -> None:
        devices = await DeviceList(self.coordinator.hass).devices()
        self.shown = {device.id for device in devices if not device.hidden}
        self._forget({device.id for device in devices})
        await self._make([device for device in devices if not device.hidden])
        if self.on:
            self.figures = await self._read(devices)
        for sensor in self.on:
            sensor.async_write_ha_state()

    async def _read(self, devices: list[Device]) -> DeviceFigures:
        found, wanted = DeviceFigures(), {sensor.kind for sensor in self.on}
        zone = self.coordinator.data.definition.timezone
        for kind in (TODAY, BILL):
            costs = kind in wanted and await device_costs(self.coordinator, devices, (kind, None))
            if costs:
                found.costs[kind] = {row["id"]: row for row in costs["devices"]}
                found.first[kind] = local_midnight(
                    datetime.fromisoformat(costs["first"]).date(), zone
                )
        ran = [sensor.device for sensor in self.on if sensor.kind == LAST_RUN]
        if ran:
            found.runs = await device_runs(self.coordinator, devices, ran)
        return found

    async def _make(self, devices: list[Device]) -> None:
        """Add the sensors of a new device, and add them again under a new name."""
        fresh = [device for device in devices if self._names.get(device.id) != device.name]
        renamed = {device.id for device in fresh if device.id in self._names}
        for sensor in [sensor for sensor in self.on if sensor.device in renamed]:
            await sensor.async_remove()
        self._names |= {device.id: device.name for device in fresh}
        self._add(
            DeviceSensor(self, device, description)
            for device in fresh for description in DEVICE_SENSORS
        )

    @callback
    def _forget(self, listed: set[str]) -> None:
        """Remove the sensors of a device that is no longer in the Energy dashboard's list."""
        registry, entry = er.async_get(self.coordinator.hass), self.coordinator.config_entry
        ours = f"{self.coordinator.fuel.key}_{_key('', '')}"
        kept = {
            f"{self.coordinator.fuel.key}_{_key(device, description.key)}"
            for device in listed for description in DEVICE_SENSORS
        }
        for row in er.async_entries_for_config_entry(registry, entry.entry_id):
            if row.unique_id.startswith(ours) and row.unique_id not in kept:
                registry.async_remove(row.entity_id)
        self._names = {device: name for device, name in self._names.items() if device in listed}


def _key(device: str, kind: str) -> str:
    return f"device_cost:{device}:{kind}" if device else "device_cost:"


def _cost_description(kind: str) -> SensorEntityDescription:
    return SensorEntityDescription(
        key=kind, translation_key=f"device_cost_{kind}", state_class=SensorStateClass.TOTAL,
        device_class=SensorDeviceClass.MONETARY, suggested_display_precision=2,
        entity_registry_enabled_default=False,
    )


DEVICE_SENSORS = (
    _cost_description(TODAY),
    _cost_description(BILL),
    SensorEntityDescription(
        key=LAST_RUN, translation_key="device_cost_last_run",
        device_class=SensorDeviceClass.MONETARY, suggested_display_precision=2,
        entity_registry_enabled_default=False,
    ),
)


class DeviceSensor(TariffEntity, SensorEntity):
    """What one device cost."""

    def __init__(
        self, sensors: DeviceSensors, device: Device, description: SensorEntityDescription
    ) -> None:
        super().__init__(sensors.coordinator, _key(device.id, description.key))
        self.entity_description = description
        self.device, self.kind = device.id, description.key
        self._sensors = sensors
        self._attr_translation_placeholders = {"device": device.name}
        self._attr_native_unit_of_measurement = sensors.coordinator.data.definition.currency

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self._sensors.on.add(self)
        self.async_on_remove(lambda: self._sensors.on.discard(self))
        self._sensors.async_ask()

    @property
    def available(self) -> bool:
        """A device hidden or left out on the dashboard has no cost of its own."""
        return super().available and self.device in self._sensors.shown

    @property
    def _row(self) -> dict[str, Any]:
        return self._sensors.figures.costs.get(self.kind, {}).get(self.device, {})

    @property
    def _runs(self) -> list[Run]:
        return self._sensors.figures.runs.get(self.device, [])

    @property
    def native_value(self) -> float | None:
        if self.kind != LAST_RUN:
            return self._row.get("cost")
        return round(self._runs[-1].cost, 2) if self._runs else None

    @property
    def last_reset(self) -> datetime | None:
        return self._sensors.figures.first.get(self.kind)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        if self.kind != LAST_RUN:
            return {"kwh": self._row["kwh"], "without_solar_and_battery": self._row["without"]} \
                if self._row else None
        if not self._runs:
            return None
        last, count = self._runs[-1], len(self._runs)
        return {
            "started": last.start.isoformat(), "ended": last.end.isoformat(),
            "minutes": round((last.end - last.start).total_seconds() / 60),
            "kwh": round(last.kwh, 3), "runs_in_10_days": count,
            "average_cost": round(sum(run.cost for run in self._runs) / count, 2),
        }


@callback
def async_setup_device_sensors(coordinator: TariffCoordinator, add: AddEntities) -> None:
    """Follow the Energy dashboard's devices for as long as the entry is loaded."""
    coordinator.config_entry.async_on_unload(DeviceSensors(coordinator, add).async_start())
