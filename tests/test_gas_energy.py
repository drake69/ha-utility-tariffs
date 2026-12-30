"""The energy in a cubic metre of gas: typed as a bill prints it, and changed from a day."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.core import HomeAssistant
from utility_tariffs_lib.tariff import SlotEnergy

from custom_components.utility_tariffs.const import (
    CONF_GAS_FIGURES,
    CONF_GAS_FROM,
    CONF_HEATING_VALUE,
    CONF_IMPORT_ENERGY,
    CONF_KWH_PER_M3,
    CONF_PRESSURE_FACTOR,
)
from custom_components.utility_tariffs.energy_store import EnergyStore
from custom_components.utility_tariffs.gas_energy import (
    MAX_FIGURES,
    GasEnergy,
    figure_error,
    gas_energy,
    with_figure,
)
from tests.options_support import open_menu
from tests.support.fuel import GAS, NOON, coordinator_of, options_of, setup_fuel
from tests.support.meters import METER, pass_minute, set_meter

M3 = "m\u00b3"
TODAY = date(2026, 11, 14)
DUBLIN = ZoneInfo("Europe/Dublin")
FIRST = {CONF_KWH_PER_M3: 11.0, CONF_GAS_FIGURES: [{"from": None, CONF_KWH_PER_M3: 11.0}]}


def test_a_heating_value_and_a_pressure_factor_give_the_energy() -> None:
    typed = {CONF_HEATING_VALUE: 38.61, CONF_PRESSURE_FACTOR: 1.0109}

    saved = with_figure({}, typed, TODAY)

    assert saved[CONF_KWH_PER_M3] == pytest.approx(38.61 * 1.0109 / 3.6, abs=1e-6)
    assert saved[CONF_GAS_FIGURES] == [
        {"from": None, CONF_KWH_PER_M3: saved[CONF_KWH_PER_M3], **typed}
    ]


def test_a_heating_value_alone_needs_no_factor() -> None:
    assert with_figure({}, {CONF_HEATING_VALUE: 36.0}, TODAY)[CONF_KWH_PER_M3] == 10.0


def test_the_first_figure_is_for_every_day() -> None:
    gas = gas_energy(with_figure({}, {CONF_KWH_PER_M3: 11.0, CONF_GAS_FROM: "2026-11-01"}, TODAY))

    assert gas is not None
    assert gas.on(date(2020, 1, 1)) == gas.latest == 11.0


@pytest.mark.parametrize(
    ("typed", "starts"),
    [({}, TODAY), ({CONF_GAS_FROM: "2026-10-20"}, date(2026, 10, 20))],
)
def test_a_changed_figure_starts_on_its_day(typed: dict[str, str], starts: date) -> None:
    gas = gas_energy(with_figure(FIRST, {CONF_KWH_PER_M3: 10.0, **typed}, TODAY))

    assert gas is not None
    assert (gas.on(starts - timedelta(days=1)), gas.on(starts)) == (11.0, 10.0)


def test_a_page_saved_unchanged_adds_no_figure() -> None:
    bill = with_figure({}, {CONF_HEATING_VALUE: 38.61, CONF_PRESSURE_FACTOR: 1.0109}, TODAY)
    shown = {
        CONF_KWH_PER_M3: bill[CONF_KWH_PER_M3],
        CONF_HEATING_VALUE: 38.61,
        CONF_PRESSURE_FACTOR: 1.0109,
    }

    assert with_figure(bill, shown, TODAY) == bill


def test_the_way_that_was_changed_counts() -> None:
    bill = with_figure({}, {CONF_HEATING_VALUE: 36.0}, TODAY)

    energy = with_figure(bill, {CONF_KWH_PER_M3: 11.0, CONF_HEATING_VALUE: 36.0}, TODAY)
    heating = with_figure(bill, {CONF_KWH_PER_M3: 10.0, CONF_HEATING_VALUE: 37.8}, TODAY)

    assert energy[CONF_KWH_PER_M3] == 11.0
    assert CONF_HEATING_VALUE not in energy[CONF_GAS_FIGURES][-1]
    assert heating[CONF_KWH_PER_M3] == 10.5


def test_a_figure_for_a_day_already_held_replaces_it() -> None:
    twice = with_figure(
        with_figure(FIRST, {CONF_KWH_PER_M3: 10.0, CONF_GAS_FROM: "2026-11-01"}, TODAY),
        {CONF_KWH_PER_M3: 10.2, CONF_GAS_FROM: "2026-11-01"},
        TODAY,
    )

    assert [row[CONF_KWH_PER_M3] for row in twice[CONF_GAS_FIGURES]] == [11.0, 10.2]


def test_an_earlier_day_leaves_the_newest_figure_the_newest() -> None:
    newest = with_figure(FIRST, {CONF_KWH_PER_M3: 10.0, CONF_GAS_FROM: "2026-11-10"}, TODAY)

    filled = with_figure(newest, {CONF_KWH_PER_M3: 10.6, CONF_GAS_FROM: "2026-10-10"}, TODAY)

    assert [row[CONF_KWH_PER_M3] for row in filled[CONF_GAS_FIGURES]] == [11.0, 10.6, 10.0]
    assert filled[CONF_KWH_PER_M3] == 10.0


def test_a_figure_changed_by_an_older_version_stands_alone() -> None:
    gas = gas_energy({**FIRST, CONF_KWH_PER_M3: 10.4})

    assert gas == GasEnergy(((None, 10.4),))


def test_the_oldest_figures_are_let_go() -> None:
    saved: dict[str, Any] = {}
    for number in range(MAX_FIGURES + 5):
        day = date(2020, 1, 1) + timedelta(days=30 * number)
        typed = {CONF_KWH_PER_M3: 10 + number / 100, CONF_GAS_FROM: day.isoformat()}
        saved = with_figure(saved, typed, TODAY)

    assert len(saved[CONF_GAS_FIGURES]) == MAX_FIGURES
    assert saved[CONF_GAS_FIGURES][0]["from"] is None


def test_clearing_the_figure_clears_all_of_them() -> None:
    assert gas_energy(with_figure(FIRST, {}, TODAY)) is None


@pytest.mark.parametrize(
    ("typed", "error"),
    [
        ({CONF_PRESSURE_FACTOR: 1.01}, "gas_needs_heating_value"),
        ({CONF_KWH_PER_M3: 11, CONF_GAS_FROM: "2026-11-15"}, "gas_figure_not_started"),
        ({CONF_KWH_PER_M3: 11, CONF_GAS_FROM: "2026-11-14"}, None),
        ({}, None),
    ],
)
def test_figures_that_cannot_be_used_are_refused(typed: dict[str, Any], error: str | None) -> None:
    assert figure_error(typed, TODAY) == error


@pytest.mark.parametrize("stored", [None, [], "x", [["2026-13-01", 11]], [[None, 0]]])
def test_figures_that_cannot_be_read_are_none(stored: Any) -> None:
    assert GasEnergy.from_storage(stored) is None


async def _booked(hass: HomeAssistant, *days: int) -> EnergyStore:
    store = EnergyStore(hass, "gas_test", DUBLIN)
    await store.async_load()
    for day in days:
        start = datetime(2026, 11, day, 12, tzinfo=DUBLIN)
        store.record(SlotEnergy(flows={"import": 11.0}), start, start + timedelta(minutes=30))
    return store


def _used(store: EnergyStore, day: int) -> float:
    held = store.history.get(date(2026, 11, day))
    assert held is not None
    return sum(held.flows["import"])


async def test_saved_use_is_counted_again_once_from_the_day_of_a_new_figure(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, hass_storage: dict[str, Any]
) -> None:
    freezer.move_to(NOON)
    before, after = GasEnergy(((None, 11.0),)), GasEnergy(((None, 11.0), (date(2026, 11, 10), 10.0)))
    store = await _booked(hass, 9, 10)
    assert store.count_gas(before) is False  # taken as counted with the figure of then

    assert store.count_gas(after) is True
    await store.async_save()
    again = EnergyStore(hass, "gas_test", DUBLIN)
    await again.async_load()

    assert again.count_gas(after) is False
    assert (_used(again, 9), _used(again, 10)) == (pytest.approx(11.0), pytest.approx(10.0))


async def _meters_page(hass: HomeAssistant, entry: Any) -> Any:
    menu = await open_menu(hass, entry.entry_id)
    return await hass.config_entries.options.async_configure(
        menu["flow_id"], {"next_step_id": "meters_gas"}
    )


async def _save(hass: HomeAssistant, page: Any, typed: dict[str, Any]) -> Any:
    done = await hass.config_entries.options.async_configure(page["flow_id"], typed)
    await hass.async_block_till_done()
    return done


@pytest.mark.parametrize(("unit", "expected"), [(M3, 1.0), ("kWh", 1.1)])
async def test_a_figure_typed_for_a_past_day_moves_only_a_volume_meter(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    stores: list[str],
    hass_storage: dict[str, Any],
    unit: str,
    expected: float,
) -> None:
    freezer.move_to(NOON)
    set_meter(hass, METER, 100.0, unit)
    entry = await setup_fuel(hass, GAS, options={CONF_IMPORT_ENERGY: METER, CONF_KWH_PER_M3: 11.0})
    set_meter(hass, METER, 100.1 if unit == M3 else 101.1, unit)
    await pass_minute(hass, freezer)
    page = await _meters_page(hass, entry)

    await _save(hass, page, {
        CONF_IMPORT_ENERGY: METER, CONF_KWH_PER_M3: 11.0, CONF_HEATING_VALUE: 36.0,
        CONF_GAS_FROM: "2026-11-14",
    })
    await pass_minute(hass, freezer)

    accountant = coordinator_of(entry, "gas").accountant
    assert accountant is not None
    assert _used(accountant.store, 14) == pytest.approx(expected)
    assert options_of(entry, "gas")[CONF_KWH_PER_M3] == 10.0
    await hass.config_entries.async_unload(entry.entry_id)


async def test_the_gas_page_refuses_a_factor_alone_and_keeps_what_was_typed(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, stores: list[str]
) -> None:
    freezer.move_to(NOON)
    set_meter(hass, METER, 100.0, M3)
    entry = await setup_fuel(hass, GAS)
    page = await _meters_page(hass, entry)

    refused = await _save(hass, page, {CONF_IMPORT_ENERGY: METER, CONF_PRESSURE_FACTOR: 1.01})

    assert refused["errors"] == {"base": "gas_needs_heating_value"}
    shown = {str(k): (k.description or {}).get("suggested_value") for k in refused["data_schema"].schema}
    assert shown[CONF_PRESSURE_FACTOR] == 1.01
    await hass.config_entries.async_unload(entry.entry_id)
