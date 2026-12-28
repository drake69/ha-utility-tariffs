"""A gas meter that counts volume is read as energy, with the kWh in a cubic metre."""

from __future__ import annotations

from datetime import date
from typing import Any

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.config_entries import SOURCE_USER
from homeassistant.core import HomeAssistant, State
from homeassistant.data_entry_flow import FlowResultType

from custom_components.utility_tariffs.const import (
    CONF_IMPORT_ENERGY,
    CONF_KWH_PER_M3,
    DOMAIN,
)
from custom_components.utility_tariffs.meter import quantity_of
from tests.options_support import open_menu
from tests.support.fuel import GAS, NOON, options_of, setup_fuel
from tests.support.manual import BASE, flow_step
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


@pytest.mark.parametrize(
    ("unit", "measured", "amount"),
    [
        ("m3", "ft\u00b3", 0.028317),
        ("m3", "gal", 0.0037854),
        ("l", "gal", 3.7854),
        ("kWh", "MJ", 0.27778),
        ("kWh", "GJ", 277.78),
    ],
)
def test_meters_in_other_countries_units_are_read(unit: str, measured: str, amount: float) -> None:
    state = State(METER, "1", {"unit_of_measurement": measured})

    assert quantity_of(state, unit) == pytest.approx(amount, rel=1e-4)


async def _own_rates(hass: HomeAssistant, service: str, **template: str) -> Any:
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    result = await flow_step(hass, result, {"service": service})
    result = await flow_step(hass, result, {"country": "IE"})
    result = await flow_step(hass, result, {"tariff": "Type in my own rates"})
    result = await flow_step(hass, result, {"template": "blank", **template})
    price = next(k for k in result["data_schema"].schema if str(k) == "base_rate")
    per = result["data_schema"].schema[price].config["unit_of_measurement"]
    result = await flow_step(hass, result, {**BASE, "base_rate": 1.2, "export_rate": 0.0})
    result = await flow_step(hass, result, {"next_step_id": "manual_done"})
    return per, result


@pytest.mark.parametrize(
    ("service", "template"), [("gas", {"price_unit": "m3"}), ("water", {})]
)
async def test_own_rates_by_volume_price_and_count_cubic_metres(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    stores: list[str],
    service: str,
    template: dict[str, str],
) -> None:
    freezer.move_to(NOON)
    set_meter(hass, METER, 100.0, M3)
    per, result = await _own_rates(hass, service, **template)
    assert per.endswith("/m\u00b3")

    result = await flow_step(hass, result, {CONF_IMPORT_ENERGY: METER})
    await hass.async_block_till_done()
    entry = result["result"]
    accountant = next(iter(entry.runtime_data.values())).accountant
    assert accountant is not None
    set_meter(hass, METER, 100.5, M3)
    await pass_minute(hass, freezer)

    day = accountant.store.history.get(date(2026, 11, 14))
    assert day is not None
    assert sum(day.flows["import"]) == pytest.approx(0.5)
    used = hass.states.get(f"sensor.{service}_tariff_{service}_used_this_bill_period")
    if used is not None:
        assert used.attributes["unit_of_measurement"] == M3
    await hass.config_entries.async_unload(entry.entry_id)


async def test_own_gas_rates_by_volume_refuse_an_energy_meter(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, stores: list[str]
) -> None:
    freezer.move_to(NOON)
    set_meter(hass, METER, 100.0)
    _, result = await _own_rates(hass, "gas", price_unit="m3")

    result = await flow_step(hass, result, {CONF_IMPORT_ENERGY: METER})

    assert result["errors"] == {"base": "gas_needs_volume"}
