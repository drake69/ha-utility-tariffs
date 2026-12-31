"""Which power sensors of the Energy dashboard the live picture reads."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest
from homeassistant.core import HomeAssistant

from custom_components.utility_tariffs.board import BillBook, board_of
from custom_components.utility_tariffs.const import (
    CONF_BATTERY_DISCHARGE_ENERGY,
    CONF_IMPORT_ENERGY,
)
from custom_components.utility_tariffs.live_power import live_power
from tests.support.devices import grid_source, list_devices
from tests.support.fuel import coordinator_of, setup_fuel
from tests.support.meters import METER, set_meter

GRID = grid_source(METER, stat_rate="sensor.grid_power")
SOLAR = {
    "type": "solar", "stat_energy_from": "sensor.pv", "stat_rate": "sensor.pv_power",
    "config_entry_solar_forecast": None,
}
BATTERY = {
    "type": "battery", "stat_energy_from": "sensor.out", "stat_energy_to": "sensor.in",
    "stat_rate": "sensor.battery_power",
}

OPTIONS = {CONF_IMPORT_ENERGY: METER, CONF_BATTERY_DISCHARGE_ENERGY: "sensor.out"}
ALL = {
    "grid": ["sensor.grid_power"], "solar": ["sensor.pv_power"], "battery": ["sensor.battery_power"],
}


@pytest.fixture(autouse=True)
def _enable_custom_integrations(recorder_mock: object, enable_custom_integrations: None) -> None:
    """Start the recorder before `hass`."""


@pytest.fixture
async def home(hass: HomeAssistant, use_store: Callable[..., Any]) -> Any:
    for meter in OPTIONS.values():
        set_meter(hass, meter, 100.0)
    return coordinator_of(await setup_fuel(hass, options=OPTIONS))


def _without(source: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in source.items() if key != "stat_rate"}


async def test_a_dashboard_with_every_power_sensor_is_read(hass: HomeAssistant, home: Any) -> None:
    assert await live_power(hass, home) is None  # the dashboard has no source yet

    await list_devices(hass, energy_sources=[GRID, SOLAR, BATTERY])

    assert await live_power(hass, home) == ALL
    assert (await board_of(hass, home, BillBook()))["power_sensors"] == ALL


@pytest.mark.parametrize(
    "sources",
    [
        [_without(GRID), SOLAR, BATTERY],
        [GRID, _without(SOLAR), BATTERY],
        [GRID, SOLAR, {**BATTERY, "stat_rate": "supplier:battery_power"}],  # a statistic is never live
        [GRID, SOLAR],  # the home has a battery meter, so its power is missing
        [GRID, grid_source("sensor.second", stat_rate="sensor.second_power"), SOLAR, BATTERY],
    ],
)
async def test_a_sum_with_a_part_missing_is_left_to_the_meters(
    hass: HomeAssistant, home: Any, sources: list[dict[str, Any]]
) -> None:
    await list_devices(hass, energy_sources=sources)

    assert await live_power(hass, home) is None


async def test_a_grid_read_by_another_sensor_is_still_the_only_home(
    hass: HomeAssistant, home: Any
) -> None:
    other = grid_source("sensor.same_meter_elsewhere", stat_rate="sensor.grid_power")
    await list_devices(hass, energy_sources=[other, SOLAR, BATTERY])

    assert await live_power(hass, home) == ALL
