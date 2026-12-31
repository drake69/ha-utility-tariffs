"""The gas price for a cubic metre, shown beside a price per kWh."""

from __future__ import annotations

from typing import Any

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.core import HomeAssistant

from custom_components.utility_tariffs.const import (
    CONF_GAS_FIGURES,
    CONF_IMPORT_ENERGY,
    CONF_KWH_PER_M3,
)
from tests.options_support import open_menu
from tests.support.fuel import DATA, GAS, NOON, setup_fuel
from tests.support.meters import METER, set_meter

M3 = "m\u00b3"
SENSOR = "sensor.gas_tariff_gas_price_per_m3"
PRICE = "sensor.gas_tariff_gas_price"
DATED = {CONF_KWH_PER_M3: 12.0, CONF_GAS_FIGURES: [
    {"from": None, CONF_KWH_PER_M3: 10.0}, {"from": "2026-11-15", CONF_KWH_PER_M3: 12.0},
]}


def _price(hass: HomeAssistant, entity_id: str) -> float:
    state = hass.states.get(entity_id)
    assert state is not None, entity_id
    return float(state.state)


@pytest.mark.parametrize(("options", "energy"), [({CONF_KWH_PER_M3: 11.2}, 11.2), (DATED, 10.0)])
async def test_the_price_of_a_cubic_metre_uses_the_figure_of_the_day(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, stores: list[str],
    options: dict[str, Any], energy: float,
) -> None:
    freezer.move_to(NOON)
    await setup_fuel(hass, GAS, options=options)

    state = hass.states.get(SENSOR)
    assert state is not None
    assert float(state.state) == pytest.approx(_price(hass, PRICE) * energy)
    assert state.attributes["unit_of_measurement"] == f"EUR/{M3}"
    assert state.attributes["kwh_per_m3"] == energy


@pytest.mark.parametrize("plan", [GAS, DATA])
async def test_there_is_no_such_sensor_without_a_figure_or_for_electricity(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, stores: list[str], plan: dict[str, str],
) -> None:
    freezer.move_to(NOON)
    await setup_fuel(hass, plan, options={} if plan is GAS else {CONF_KWH_PER_M3: 11.0})

    assert not [i for i in hass.states.async_entity_ids("sensor") if i.endswith("per_m3")]


async def test_the_sensor_comes_and_goes_with_the_figure(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, stores: list[str]
) -> None:
    freezer.move_to(NOON)
    set_meter(hass, METER, 100.0)
    entry = await setup_fuel(hass, GAS, options={CONF_IMPORT_ENERGY: METER})

    async def save(**typed: float) -> None:
        menu = await open_menu(hass, entry.entry_id)
        page = await hass.config_entries.options.async_configure(
            menu["flow_id"], {"next_step_id": "meters_gas"}
        )
        await hass.config_entries.options.async_configure(
            page["flow_id"], {CONF_IMPORT_ENERGY: METER, **typed}
        )
        await hass.async_block_till_done()

    assert hass.states.get(SENSOR) is None
    await save(**{CONF_KWH_PER_M3: 11.0})
    assert _price(hass, SENSOR) == pytest.approx(_price(hass, PRICE) * 11.0)
    await save()
    assert hass.states.get(SENSOR) is None
    await hass.config_entries.async_unload(entry.entry_id)
