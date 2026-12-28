"""A gas meter that counts volume is read as energy, with the kWh in a cubic metre."""

from __future__ import annotations

from datetime import date

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.core import HomeAssistant, State
from homeassistant.data_entry_flow import FlowResultType

from custom_components.utility_tariffs.const import CONF_IMPORT_ENERGY, CONF_KWH_PER_M3
from custom_components.utility_tariffs.meter import quantity_of
from tests.options_support import open_menu
from tests.support.fuel import GAS, NOON, options_of, setup_fuel
from tests.support.meters import METER, pass_minute, set_meter

M3 = "m\u00b3"


@pytest.mark.parametrize(
    ("unit", "value", "kwh"),
    [(M3, "10", 110.0), ("ft\u00b3", "1000", 311.49), ("CCF", "1", 31.149), ("kWh", "10", 10.0)],
)
def test_a_gas_volume_is_read_as_energy(unit: str, value: str, kwh: float) -> None:
    state = State(METER, value, {"unit_of_measurement": unit})

    assert quantity_of(state, "kWh", 11.0) == pytest.approx(kwh, abs=0.01)


def test_a_gas_volume_without_a_factor_is_not_read() -> None:
    assert quantity_of(State(METER, "10", {"unit_of_measurement": M3})) is None


async def test_a_cubic_metre_meter_books_kwh(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, stores: list[str]
) -> None:
    freezer.move_to(NOON)
    set_meter(hass, METER, 100.0, M3)
    entry = await setup_fuel(
        hass, GAS, options={CONF_IMPORT_ENERGY: METER, CONF_KWH_PER_M3: 11.0}
    )
    accountant = next(iter(entry.runtime_data.values())).accountant
    assert accountant is not None

    set_meter(hass, METER, 100.1, M3)
    await pass_minute(hass, freezer)

    day = accountant.store.history.get(date(2026, 11, 14))
    assert day is not None
    assert sum(day.flows["import"]) == pytest.approx(1.1)


async def test_the_gas_meter_page_asks_for_the_factor_of_a_volume_meter(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, stores: list[str]
) -> None:
    freezer.move_to(NOON)
    set_meter(hass, METER, 100.0, M3)
    entry = await setup_fuel(hass, GAS)
    menu = await open_menu(hass, entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        menu["flow_id"], {"next_step_id": "meters_gas"}
    )

    refused = await hass.config_entries.options.async_configure(
        result["flow_id"], {CONF_IMPORT_ENERGY: METER}
    )
    saved = await hass.config_entries.options.async_configure(
        refused["flow_id"], {CONF_IMPORT_ENERGY: METER, CONF_KWH_PER_M3: 11.0}
    )

    await hass.async_block_till_done()
    await hass.config_entries.async_unload(entry.entry_id)

    assert refused["type"] is FlowResultType.FORM
    assert refused["errors"] == {"base": "gas_needs_factor"}
    assert saved["type"] is FlowResultType.MENU
    assert options_of(entry, "gas")[CONF_KWH_PER_M3] == 11.0
