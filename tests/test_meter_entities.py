"""The solar meters of the Energy dashboard, read into the history and added together."""

from __future__ import annotations

from collections.abc import Callable
from datetime import date
from pathlib import Path

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.core import HomeAssistant
from homeassistant.setup import async_setup_component

from custom_components.utility_tariffs.const import (
    CONF_EXPORT_ENERGY,
    CONF_IMPORT_ENERGY,
    SOLAR_METERS,
)
from custom_components.utility_tariffs.meter_entities import option_of, reading_keys, sensors_of
from tests.support.devices import grid_source, list_devices, solar_source
from tests.support.fuel import NOON, coordinator_of, setup_fuel
from tests.support.meters import METER, pass_minute, set_meter

ROOF, SHED = "sensor.roof_solar", "sensor.shed_solar"
KEYS = (CONF_IMPORT_ENERGY, CONF_EXPORT_ENERGY, SOLAR_METERS)


@pytest.fixture(autouse=True)
def _enable_custom_integrations(recorder_mock: object, enable_custom_integrations: None) -> None:
    """Start the recorder before `hass`: the Energy dashboard needs it."""


def test_a_meter_is_one_sensor_a_list_or_nothing() -> None:
    assert sensors_of("sensor.a") == ["sensor.a"]
    assert sensors_of(["sensor.a", "", "sensor.b"]) == ["sensor.a", "sensor.b"]
    assert sensors_of(None) == sensors_of([]) == sensors_of("") == []


def test_each_sensor_is_read_under_a_key_of_its_own() -> None:
    found = reading_keys({CONF_IMPORT_ENERGY: "sensor.in", SOLAR_METERS: [ROOF, SHED]}, KEYS)

    assert found == {CONF_IMPORT_ENERGY: "sensor.in", SOLAR_METERS: ROOF, f"{SOLAR_METERS}#2": SHED}
    assert {option_of(key) for key in found} == {CONF_IMPORT_ENERGY, SOLAR_METERS}


async def _solar_home(hass: HomeAssistant, freezer: FrozenDateTimeFactory, *meters: str) -> object:
    """A fuel with an import meter, and the Energy dashboard's solar *meters*."""
    freezer.move_to(NOON)
    for entity_id, value in ((METER, 100.0), (ROOF, 10.0), (SHED, 5.0)):
        set_meter(hass, entity_id, value)
    assert await async_setup_component(hass, "energy", {})
    await list_devices(hass, energy_sources=[grid_source(METER), *map(solar_source, meters)])
    return await setup_fuel(hass, options={CONF_IMPORT_ENERGY: METER})


async def test_the_energy_dashboards_solar_meters_are_read_live_and_add_up(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, use_store: Callable[..., Path]
) -> None:
    entry = await _solar_home(hass, freezer, ROOF, SHED)
    accountant = coordinator_of(entry).accountant
    await pass_minute(hass, freezer)

    set_meter(hass, ROOF, 10.3)
    set_meter(hass, SHED, 5.2)
    await pass_minute(hass, freezer)

    assert accountant.meters_of(SOLAR_METERS) == [ROOF, SHED]
    days = accountant.store.history.between(date(2026, 1, 1), date(2026, 12, 31))
    assert sum(sum(day.flows["solar"]) for day in days) == pytest.approx(0.5)


async def test_a_change_of_solar_on_the_energy_dashboard_reads_the_new_meters(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, use_store: Callable[..., Path]
) -> None:
    entry = await _solar_home(hass, freezer, ROOF)
    assert coordinator_of(entry).accountant.meters_of(SOLAR_METERS) == [ROOF]

    await list_devices(hass, energy_sources=[grid_source(METER), solar_source(ROOF), solar_source(SHED)])
    await hass.async_block_till_done()

    assert coordinator_of(entry).accountant.meters_of(SOLAR_METERS) == [ROOF, SHED]


async def test_a_home_with_no_solar_on_the_energy_dashboard_reads_none(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, use_store: Callable[..., Path]
) -> None:
    entry = await _solar_home(hass, freezer)

    assert coordinator_of(entry).accountant.meters_of(SOLAR_METERS) == []
