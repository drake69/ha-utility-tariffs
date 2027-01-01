"""A tariff that charges per kW of connected load needs the household's load from the options."""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from utility_tariffs_lib.tariffstore import AsyncFolderCache, AsyncStore, folder_reader

from custom_components.utility_tariffs import coordinator, plan_steps
from custom_components.utility_tariffs.bill_period import period_rules
from custom_components.utility_tariffs.const import (
    CONF_CONNECTED_LOAD,
    CONF_HOUSE_ENERGY,
    CONF_IMPORT_ENERGY,
    LOAD_NAMES,
)
from custom_components.utility_tariffs.helper.store_access import TariffStoreAccess
from tests.helpers import async_reader
from tests.options_support import configure
from tests.support.building import build_store
from tests.support.fixtures import flat, write_store
from tests.support.fuel import NOON, options_of, setup_fuel, state_of
from tests.support.meters import HOUSE, pass_minute, set_meter

METER = "sensor.meter_in"
DATA = {
    "country": "IE",
    "provider": "p",
    "tariff": "load",
    "area": "all",
    "name": "P Energy Load",
}
# 10 a month for every kW of the sanctioned load, whatever the band, and no energy price.
def load_bill(name: str) -> dict[str, Any]:
    fixed = {"kind": "connected_load", "load": name, "bands": {"all": {"price": "10"}}}
    return {"total": {"kind": "sum", "of": {"fixed": fixed}}}


@pytest.fixture(params=["sanctioned"])
def load_store(
    hass: HomeAssistant,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    request: pytest.FixtureRequest,
) -> Path:
    """A built store whose one plan has a connected load charge, under the name asked for."""
    folder = write_store(tmp_path, {"p/load/1.json": flat(bill=load_bill(request.param))})
    build_store(folder)
    store = AsyncStore(async_reader(folder_reader(folder)), AsyncFolderCache(tmp_path / "cache"))
    access = TariffStoreAccess(hass, store, tmp_path / "cache")
    monkeypatch.setattr(plan_steps, "store_access", lambda _hass, _service="electricity": access)
    monkeypatch.setattr(coordinator, "store_access", lambda _hass, _service="electricity": access)
    return folder


def test_a_set_load_becomes_the_rule_under_every_name_the_store_uses() -> None:
    rules = period_rules({CONF_CONNECTED_LOAD: 5.5}, lambda _day: False)

    assert rules.load_kw == dict.fromkeys(LOAD_NAMES, Decimal("5.5"))


def test_no_load_set_leaves_the_rule_empty() -> None:
    assert period_rules({}, lambda _day: False).load_kw == {}


@pytest.mark.parametrize(
    "load_store",
    ["sanctioned", "contracted_power", "contracted", "agreed_power", "approved_power",
     "committed_power"],
    indirect=True,
)
async def test_the_bill_charges_per_kw_of_the_load_set(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, load_store: Path
) -> None:
    freezer.move_to(NOON)
    hass.states.async_set(METER, "100", {"unit_of_measurement": "kWh"})

    await setup_fuel(hass, data=DATA, options={CONF_IMPORT_ENERGY: METER, CONF_CONNECTED_LOAD: 5})

    assert float(state_of(hass, "bill_so_far")) == 50.0  # 5 kW x 10 for the month


@pytest.mark.parametrize("load_store", ["supply_amps"], indirect=True)
async def test_a_load_that_is_not_in_kw_gives_no_bill_from_the_kw_setting(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, load_store: Path
) -> None:
    freezer.move_to(NOON)
    hass.states.async_set(METER, "100", {"unit_of_measurement": "kWh"})

    await setup_fuel(hass, data=DATA, options={CONF_IMPORT_ENERGY: METER, CONF_CONNECTED_LOAD: 5})

    assert state_of(hass, "bill_so_far") == "unknown"


async def test_there_is_no_bill_until_the_load_is_set(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, load_store: Path
) -> None:
    freezer.move_to(NOON)
    hass.states.async_set(METER, "100", {"unit_of_measurement": "kWh"})

    await setup_fuel(hass, data=DATA, options={CONF_IMPORT_ENERGY: METER})

    assert state_of(hass, "bill_so_far") == "unknown"


async def test_no_sensor_fails_while_the_load_is_unset(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    load_store: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    freezer.move_to(NOON)
    set_meter(hass, METER, 100.0)
    set_meter(hass, HOUSE, 50.0)
    options = {CONF_IMPORT_ENERGY: METER, CONF_HOUSE_ENERGY: HOUSE}
    await setup_fuel(hass, data=DATA, options=options)
    set_meter(hass, METER, 100.5)
    set_meter(hass, HOUSE, 51.0)
    await pass_minute(hass, freezer)

    assert state_of(hass, "cost_last_30_days") == "unknown"
    assert "Traceback" not in caplog.text


async def test_the_options_keep_the_connected_load(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, load_store: Path
) -> None:
    freezer.move_to(NOON)
    entry = await setup_fuel(hass, data=DATA)

    flow = await configure(hass, entry.entry_id, bills={CONF_CONNECTED_LOAD: 4.5})

    assert flow["type"] is FlowResultType.CREATE_ENTRY
    assert options_of(entry)[CONF_CONNECTED_LOAD] == 4.5
    await hass.async_block_till_done()
    await hass.config_entries.async_unload(entry.entry_id)

