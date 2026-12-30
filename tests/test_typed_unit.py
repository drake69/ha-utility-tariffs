"""Own gas rates typed per MJ: saved per kWh, and shown per MJ again."""

from __future__ import annotations

from typing import Any

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.config_entries import SOURCE_USER
from homeassistant.core import HomeAssistant

from custom_components.utility_tariffs.const import (
    CONF_HEATING_VALUE,
    CONF_IMPORT_ENERGY,
    CONF_KWH_PER_M3,
    CONF_MANUAL,
    CONF_PRESSURE_FACTOR,
    CONF_TYPED_UNIT,
    DOMAIN,
)
from custom_components.utility_tariffs.typed_unit import as_saved, as_typed
from tests.options_support import open_menu
from tests.support.fuel import NOON, options_of, subentry_of
from tests.support.manual import BASE, flow_step
from tests.support.meters import METER, set_meter

RATES = {
    CONF_TYPED_UNIT: "MJ", "base_rate": 0.0385, "export_rate": 0.0, "standing_charge": 0.8,
    "vat_rate": 10.0,
    "periods": [{"name": "Peak", "rate": 0.05, "days": "every"}],
    "tiers": [{"rate": 0.04, "upto": 90}, {"rate": 0.03, "upto": None}],
}


def test_only_what_holds_energy_is_converted() -> None:
    saved = as_saved(RATES)

    assert saved["base_rate"] == pytest.approx(0.1386)
    assert saved["periods"][0]["rate"] == pytest.approx(0.18)
    assert saved["tiers"][0] == {"rate": pytest.approx(0.144), "upto": pytest.approx(25)}
    assert saved["tiers"][1] == {"rate": pytest.approx(0.108), "upto": None}
    assert (saved["standing_charge"], saved["vat_rate"]) == (0.8, 10.0)


def test_rates_saved_and_read_again_are_what_was_typed() -> None:
    assert as_typed(as_saved(RATES)) == RATES


def test_rates_per_kwh_stay_as_they_are() -> None:
    rates = {"base_rate": 0.1}
    assert as_saved(rates) == as_typed(rates) == rates


def _price_field(form: Any) -> Any:
    return next(k for k in form["data_schema"].schema if str(k) == "base_rate")


async def _new_gas_rates(hass: HomeAssistant) -> Any:
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    for typed in (
        {"service": "gas"}, {"country": "IE"}, {"tariff": "Type in my own rates"},
        {"template": "blank", "price_unit": "mj"},
    ):
        result = await flow_step(hass, result, typed)
    assert result["data_schema"].schema[_price_field(result)].config[
        "unit_of_measurement"
    ].endswith("/MJ")
    result = await flow_step(hass, result, {**BASE, "base_rate": 0.0385, "export_rate": 0.0})
    return await flow_step(hass, result, {"next_step_id": "manual_done"})


async def test_gas_rates_typed_per_mj_price_a_volume_meter(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, stores: list[str]
) -> None:
    freezer.move_to(NOON)
    set_meter(hass, METER, 100.0, "m\u00b3")
    result = await _new_gas_rates(hass)

    result = await flow_step(hass, result, {
        CONF_IMPORT_ENERGY: METER, CONF_HEATING_VALUE: 38.61, CONF_PRESSURE_FACTOR: 1.0109,
    })
    await hass.async_block_till_done()

    entry = result["result"]
    rates = subentry_of(entry, "gas").data[CONF_MANUAL]
    assert (rates[CONF_TYPED_UNIT], rates["base_rate"]) == ("MJ", pytest.approx(0.1386))
    assert options_of(entry, "gas")[CONF_KWH_PER_M3] == pytest.approx(10.842, abs=0.001)
    price = hass.states.get("sensor.gas_tariff_gas_price")
    assert price is not None
    assert float(price.state) == pytest.approx(0.1386 * 1.09, abs=1e-4)
    await hass.config_entries.async_unload(entry.entry_id)


async def test_rates_typed_per_mj_are_edited_per_mj(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, stores: list[str]
) -> None:
    freezer.move_to(NOON)
    result = await flow_step(hass, await _new_gas_rates(hass), {})
    await hass.async_block_till_done()
    entry = result["result"]
    before = subentry_of(entry, "gas").data[CONF_MANUAL]
    menu = await open_menu(hass, entry.entry_id)
    flow = hass.config_entries.options

    form = await flow.async_configure(menu["flow_id"], {"next_step_id": "tariff_gas"})
    form = await flow.async_configure(form["flow_id"], {"next_step_id": "manual_edit"})

    field = _price_field(form)
    assert field.default() == 0.0385
    assert form["data_schema"].schema[field].config["unit_of_measurement"].endswith("/MJ")
    typed = {**BASE, "base_rate": 0.0385, "export_rate": 0.0}
    del typed["name"], typed["country"]
    asked = {str(k) for k in form["data_schema"].schema}
    form = await flow.async_configure(
        form["flow_id"], {k: v for k, v in {**BASE, **typed}.items() if k in asked}
    )
    while form["type"] == "menu" and "manual_done" in form["menu_options"]:
        form = await flow.async_configure(form["flow_id"], {"next_step_id": "manual_done"})
    await hass.async_block_till_done()
    assert form.get("errors") in (None, {})
    after = subentry_of(entry, "gas").data[CONF_MANUAL]
    assert after["base_rate"] == before["base_rate"]
    assert after[CONF_TYPED_UNIT] == "MJ"
    await hass.config_entries.async_unload(entry.entry_id)
