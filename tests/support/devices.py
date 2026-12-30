"""Device sensors on a test Home Assistant: their statistics and the Energy dashboard's list."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from homeassistant.components.energy.data import async_get_manager
from homeassistant.components.recorder.models import (
    StatisticData,
    StatisticMeanType,
    StatisticMetaData,
)
from homeassistant.components.recorder.statistics import async_import_statistics
from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.components.recorder.common import (
    async_wait_recording_done,
)

OVEN, HEATER = "sensor.oven_energy", "sensor.heater_energy"


def show_sensor(hass: HomeAssistant, entity_id: str, name: str, **attributes: Any) -> None:
    hass.states.async_set(entity_id, "10", {
        "friendly_name": name, "device_class": "energy", "state_class": "total_increasing",
        "unit_of_measurement": "kWh", **attributes,
    })


async def record_hours(
    hass: HomeAssistant, entity_id: str, first: datetime, kwh: list[float]
) -> None:
    """Write what a sensor counted in each hour from *first*, as its long-term statistics."""
    rows, total = [StatisticData(start=first - timedelta(hours=1), state=0.0, sum=0.0)], 0.0
    for index, used in enumerate(kwh):
        total += used
        rows.append(StatisticData(start=first + timedelta(hours=index), state=total, sum=total))
    async_import_statistics(hass, StatisticMetaData(
        mean_type=StatisticMeanType.NONE, has_sum=True, name=None, source="recorder",
        statistic_id=entity_id, unit_class="energy", unit_of_measurement="kWh",
    ), rows)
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
