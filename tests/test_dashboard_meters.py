"""The Energy dashboard's export meter and batteries, read where the options name none."""

from __future__ import annotations

from collections.abc import Callable
from datetime import date
from pathlib import Path

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.core import HomeAssistant
from homeassistant.setup import async_setup_component

from custom_components.utility_tariffs.const import (
    CONF_BATTERY_CHARGE_ENERGY,
    CONF_BATTERY_DISCHARGE_ENERGY,
    CONF_EXPORT_ENERGY,
    CONF_IMPORT_ENERGY,
    SOLAR_METERS,
)
from custom_components.utility_tariffs.dashboard_meters import filled, meters_of_sources
from tests.support.devices import battery_source, grid_source, list_devices, solar_source
from tests.support.fuel import NOON, coordinator_of, setup_fuel
from tests.support.meters import METER, pass_minute, set_meter

SOLD, ROOF = "sensor.meter_out", "sensor.roof_solar"
OUT_A, INTO_A, OUT_B, INTO_B = "sensor.a_out", "sensor.a_in", "sensor.b_out", "sensor.b_in"
OWN_SOLD = "sensor.own_out"


@pytest.fixture(autouse=True)
def _enable_custom_integrations(recorder_mock: object, enable_custom_integrations: None) -> None:
    """Start the recorder before `hass`: the Energy dashboard needs it."""


def test_each_kind_of_source_fills_its_option_and_several_of_a_kind_are_all_kept() -> None:
    older_grid = {"type": "grid", "flow_from": [{"stat_energy_from": METER}],
                  "flow_to": [{"stat_energy_to": SOLD}]}
    sources = [older_grid, solar_source(ROOF), battery_source(OUT_A, INTO_A), battery_source(OUT_B, INTO_B)]

    assert meters_of_sources(sources) == {
        CONF_EXPORT_ENERGY: [SOLD],
        CONF_BATTERY_DISCHARGE_ENERGY: [OUT_A, OUT_B],
        CONF_BATTERY_CHARGE_ENERGY: [INTO_A, INTO_B],
        SOLAR_METERS: [ROOF],
    }


def test_a_meter_chosen_in_the_options_is_never_taken_from_the_dashboard() -> None:
    found = meters_of_sources([grid_source(METER, SOLD), battery_source(OUT_A, INTO_A)])

    kept = filled({CONF_IMPORT_ENERGY: METER, CONF_EXPORT_ENERGY: OWN_SOLD}, found)

    assert CONF_EXPORT_ENERGY not in kept and CONF_IMPORT_ENERGY not in kept
    assert kept[CONF_BATTERY_CHARGE_ENERGY] == [INTO_A]


async def _home(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, options: dict[str, str], *batteries: str
) -> object:
    """A fuel with *options*, the grid with an export meter and the *batteries* on the dashboard."""
    freezer.move_to(NOON)
    for entity_id in (METER, SOLD, OWN_SOLD, OUT_A, INTO_A, OUT_B, INTO_B):
        set_meter(hass, entity_id, 10.0)
    assert await async_setup_component(hass, "energy", {})
    sources = [battery_source(f"sensor.{name}_out", f"sensor.{name}_in") for name in batteries]
    await list_devices(hass, energy_sources=[grid_source(METER, SOLD), *sources])
    return await setup_fuel(hass, options=options)


async def test_the_dashboards_batteries_and_export_are_read_live_and_add_up(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, use_store: Callable[..., Path]
) -> None:
    entry = await _home(hass, freezer, {CONF_IMPORT_ENERGY: METER}, "a", "b")
    accountant = coordinator_of(entry).accountant
    await pass_minute(hass, freezer)

    for entity_id, value in ((SOLD, 10.1), (OUT_A, 10.2), (OUT_B, 10.3), (INTO_A, 10.4)):
        set_meter(hass, entity_id, value)
    await pass_minute(hass, freezer)

    assert accountant.meters_of(CONF_BATTERY_DISCHARGE_ENERGY) == [OUT_A, OUT_B]
    days = accountant.store.history.between(date(2026, 1, 1), date(2026, 12, 31))
    totals = {flow: sum(sum(day.flows[flow]) for day in days) for flow in ("export", "battery_discharge", "battery_charge")}
    assert totals == pytest.approx({"export": 0.1, "battery_discharge": 0.5, "battery_charge": 0.4})


async def test_an_export_meter_chosen_here_is_read_and_not_the_dashboards(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, use_store: Callable[..., Path]
) -> None:
    entry = await _home(hass, freezer, {CONF_IMPORT_ENERGY: METER, CONF_EXPORT_ENERGY: OWN_SOLD})

    assert coordinator_of(entry).accountant.meters_of(CONF_EXPORT_ENERGY) == [OWN_SOLD]


async def test_a_battery_added_to_the_dashboard_is_read_after_a_reload(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, use_store: Callable[..., Path]
) -> None:
    entry = await _home(hass, freezer, {CONF_IMPORT_ENERGY: METER}, "a")

    sources = [grid_source(METER, SOLD), battery_source(OUT_A, INTO_A), battery_source(OUT_B, INTO_B)]
    await list_devices(hass, energy_sources=sources)
    await hass.async_block_till_done()

    assert coordinator_of(entry).accountant.meters_of(CONF_BATTERY_CHARGE_ENERGY) == [INTO_A, INTO_B]
