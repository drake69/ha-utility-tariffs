"""Device sensors on a test Home Assistant: their statistics and the Energy dashboard's list."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from homeassistant.components.energy.data import async_get_manager
from homeassistant.components.recorder.db_schema import StatisticsShortTerm
from homeassistant.components.recorder.models import (
    StatisticData,
    StatisticMeanType,
    StatisticMetaData,
)
from homeassistant.components.recorder.statistics import async_import_statistics
from homeassistant.core import HomeAssistant
from homeassistant.helpers import area_registry, device_registry, entity_registry
from homeassistant.helpers.recorder import get_instance
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.components.recorder.common import (
    async_wait_recording_done,
)

OVEN, HEATER = "sensor.oven_energy", "sensor.heater_energy"


def show_sensor(hass: HomeAssistant, entity_id: str, name: str, **attributes: Any) -> None:
    hass.states.async_set(entity_id, "10", {
        "friendly_name": name, "device_class": "energy", "state_class": "total_increasing",
        "unit_of_measurement": "kWh", **attributes,
    })


def _counted(first: datetime, step: timedelta, kwh: list[float]) -> list[StatisticData]:
    rows, total = [StatisticData(start=first - step, state=0.0, sum=0.0)], 0.0
    for index, used in enumerate(kwh):
        total += used
        rows.append(StatisticData(start=first + step * index, state=total, sum=total))
    return rows


def _about(entity_id: str, *, litres: bool = False) -> StatisticMetaData:
    return StatisticMetaData(
        mean_type=StatisticMeanType.NONE, has_sum=True, name=None, source="recorder",
        statistic_id=entity_id, unit_class="volume" if litres else "energy",
        unit_of_measurement="L" if litres else "kWh",
    )


async def record_hours(
    hass: HomeAssistant, entity_id: str, first: datetime, kwh: list[float], *, litres: bool = False
) -> None:
    """Write what a sensor counted in each hour from *first*, as its long-term statistics."""
    about = _about(entity_id, litres=litres)
    async_import_statistics(hass, about, _counted(first, timedelta(hours=1), kwh))
    await async_wait_recording_done(hass)


async def record_minutes(
    hass: HomeAssistant, entity_id: str, first: datetime, kwh: list[float], *, litres: bool = False
) -> None:
    """Write what a sensor counted in each five minutes from *first*, as Home Assistant does."""
    get_instance(hass).async_import_statistics(
        _about(entity_id, litres=litres), _counted(first, timedelta(minutes=5), kwh), StatisticsShortTerm
    )
    await async_wait_recording_done(hass)


async def list_devices(hass: HomeAssistant, *rows: dict[str, str], **more: Any) -> None:
    """Set the Energy dashboard's individual devices, and anything else of it given."""
    await (await async_get_manager(hass)).async_update({"device_consumption": list(rows), **more})


def grid_source(meter: str, sold: str | None = None, **changes: Any) -> dict[str, Any]:
    return {
        "type": "grid", "stat_energy_from": meter, "stat_energy_to": sold, "stat_cost": None,
        "entity_energy_price": None, "number_energy_price": None, "stat_compensation": None,
        "entity_energy_price_export": None, "number_energy_price_export": None,
        "cost_adjustment_day": 0.0, **changes,
    }


def solar_source(meter: str) -> dict[str, Any]:
    """A set of solar panels on the Energy dashboard, counted by *meter*."""
    return {"type": "solar", "stat_energy_from": meter, "config_entry_solar_forecast": None}


def battery_source(out: str, into: str) -> dict[str, Any]:
    """A battery on the Energy dashboard: its meters of what it gave and what it took."""
    return {"type": "battery", "stat_energy_from": out, "stat_energy_to": into, "stat_rate": None}


def plug_in(hass: HomeAssistant, name: str, *sensors: str, **more: Any) -> tuple[str, list[str]]:
    """A device with an energy sensor for each name given: its id and theirs."""
    entry = MockConfigEntry(domain="plugs")
    entry.add_to_hass(hass)
    area = area_registry.async_get(hass).async_get_or_create("Utility room")
    device = device_registry.async_get(hass).async_get_or_create(
        config_entry_id=entry.entry_id, identifiers={("plugs", name)}, name=name
    )
    device_registry.async_get(hass).async_update_device(device.id, area_id=area.id)
    ids = []
    for sensor in sensors:
        row = entity_registry.async_get(hass).async_get_or_create(
            "sensor", more.get("platform", "plugs"), f"{name} {sensor}", device_id=device.id,
            original_name=sensor, has_entity_name=True,
            suggested_object_id=f"{name} {sensor}",
        )
        show_sensor(hass, row.entity_id, f"{name} {sensor}")
        ids.append(row.entity_id)
    return device.id, ids


def beside(
    hass: HomeAssistant, device_id: str, entity_id: str, state: str, name: str,
    category: entity_registry.EntityCategory | None = None, **attributes: Any,
) -> str:
    """Give a device another entity, with its state. The entity's id."""
    domain, _, own = entity_id.partition(".")
    device = device_registry.async_get(hass).async_get(device_id)
    assert device is not None
    row = entity_registry.async_get(hass).async_get_or_create(
        domain, "plugs", own, device_id=device_id, original_name=name, has_entity_name=True,
        suggested_object_id=own, entity_category=category,
    )
    hass.states.async_set(
        row.entity_id, state, {"friendly_name": f"{device.name} {name}", **attributes}
    )
    return row.entity_id


async def record_level(
    hass: HomeAssistant, entity_id: str, first: datetime, values: list[float], *,
    minutes: bool = False, unit: str = "%",
) -> None:
    """Write the average of a battery level or a temperature in each hour, or each five minutes."""
    about = StatisticMetaData(
        mean_type=StatisticMeanType.ARITHMETIC, has_sum=False, name=None, source="recorder",
        statistic_id=entity_id, unit_class=None, unit_of_measurement=unit,
    )
    step = timedelta(minutes=5) if minutes else timedelta(hours=1)
    rows = [StatisticData(start=first + step * i, mean=value) for i, value in enumerate(values)]
    if minutes:
        get_instance(hass).async_import_statistics(about, rows, StatisticsShortTerm)
    else:
        async_import_statistics(hass, about, rows)
    await async_wait_recording_done(hass)
