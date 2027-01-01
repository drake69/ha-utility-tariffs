"""Paying for more connected load than the home uses, said among the ways to pay less."""

from __future__ import annotations

from collections.abc import Callable
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.components.recorder.models import (
    StatisticData,
    StatisticMeanType,
    StatisticMetaData,
)
from homeassistant.components.recorder.statistics import async_import_statistics
from homeassistant.core import HomeAssistant
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.components.recorder.common import (
    async_wait_recording_done,
)
from utility_tariffs_lib.tariff import SlotEnergy
from utility_tariffs_lib.tariffstore import layout

from custom_components.utility_tariffs.const import (
    CONF_CONNECTED_LOAD,
    CONF_IMPORT_ENERGY,
    LOAD_NAME,
)
from custom_components.utility_tariffs.insight_sensor import ways_to_save
from custom_components.utility_tariffs.spare_load import Highest, grid_peak_of, has_room
from tests.support.building import build_store
from tests.support.devices import grid_source, list_devices
from tests.support.feed import AGILE_BILL, FEED, Feed
from tests.support.fixtures import BILL, flat, tariff
from tests.support.fuel import DATA, NOON, coordinator_of, setup_fuel
from tests.support.meters import METER, set_meter

POWER = "sensor.grid_power"
LOAD = {**DATA, "tariff": "load"}
TODAY = datetime(2026, 11, 14, tzinfo=timezone.utc)
CHARGE = {
    "kind": "connected_load", "load": LOAD_NAME, "per": "year", "bands": {"all": {"price": "73"}},
}


@pytest.fixture(autouse=True)
def _enable_custom_integrations(recorder_mock: object, enable_custom_integrations: None) -> None:
    """Start the recorder before `hass`."""


@pytest.fixture
def load_plan(use_store: Callable[..., Path]) -> None:
    """`p/load`: the day and night rates, and 73 a year for each kW, 6.00 for thirty days."""
    folder = use_store()
    bill = {"total": {"kind": "sum", "of": {"energy": BILL["total"], "load": CHARGE}}}
    (folder / "ie" / "p" / "load").mkdir()
    (folder / "ie" / "p" / "load" / "1.json").write_text(
        layout.dumps_tariff(tariff(bill=bill)), "utf-8"
    )
    build_store(folder)


async def _home(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, load: float | None,
    data: dict[str, str] = LOAD,
) -> Any:
    freezer.move_to(NOON)
    set_meter(hass, METER, 100.0)
    options = {CONF_IMPORT_ENERGY: METER}
    if load is not None:
        options[CONF_CONNECTED_LOAD] = load
    return coordinator_of(await setup_fuel(hass, data, options))


def _use(coordinator: Any, days: int, kwh: float) -> None:
    """The same use in every half hour of the days before today."""
    cursor = TODAY - timedelta(days=days)
    while cursor < TODAY:
        end = cursor + timedelta(minutes=30)
        coordinator.accountant.store.record(SlotEnergy({"import": kwh}), cursor, end)
        cursor = end
    coordinator.async_update_listeners()


def _spare(coordinator: Any) -> Any:
    ways = ways_to_save(coordinator)
    found = [] if ways is None else [way for way in ways.savings if way.kind == "spare_load"]
    return found[0] if found else None


async def _record_power(hass: HomeAssistant, highest: dict[int, float], days: int) -> None:
    """Hourly statistics of the grid's power in watts: 1 kW at most, or as given for a day."""
    about = StatisticMetaData(
        mean_type=StatisticMeanType.ARITHMETIC, has_sum=False, name=None, source="recorder",
        statistic_id=POWER, unit_class="power", unit_of_measurement="W",
    )
    hass.states.async_set(POWER, "300", {"unit_of_measurement": "W", "device_class": "power"})
    async_import_statistics(hass, about, [
        StatisticData(
            start=TODAY - timedelta(days=day), mean=300.0, min=-2000.0,
            max=highest.get(day, 1.0) * 1000,
        )
        for day in range(1, days + 1)
    ])
    await async_wait_recording_done(hass)


@pytest.mark.usefixtures("load_plan")
async def test_a_home_that_never_comes_near_its_load_is_told_what_a_kw_less_saves(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    coordinator = await _home(hass, freezer, 5.5)
    _use(coordinator, 100, 1.0)  # 1 kWh in a half hour is 2 kW

    await hass.async_block_till_done()
    spare = _spare(coordinator)

    assert spare.amount == pytest.approx(6.0, abs=0.02)
    assert spare.detail == {
        "load_kw": 5.5, "highest_kw": 2.0, "days": 100, "per_kw": 1.0, "averaged": True,
    }
    state = hass.states.get("sensor.electricity_tariff_possible_saving_a_month")
    assert state is not None
    kinds = [way["kind"] for way in state.attributes["ways"]]
    assert sorted(kinds) == ["move_load", "spare_load"]
    assert state.attributes["days"] == 28
    assert float(state.state) == pytest.approx(
        sum(way["amount"] for way in state.attributes["ways"]), abs=0.01
    )


@pytest.mark.usefixtures("load_plan")
@pytest.mark.parametrize(
    ("load", "days", "kwh"),
    [
        (None, 100, 1.0),  # no load is set
        (1.0, 100, 0.1),  # nothing left to give up
        (3.5, 100, 1.0),  # a half hour at 2 kW can hide a peak the supply would cut
        (5.5, 80, 1.0),  # less than a season is recorded
    ],
)
async def test_nothing_is_said_when_it_is_not_sure(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, load: float | None, days: int, kwh: float
) -> None:
    coordinator = await _home(hass, freezer, load)
    _use(coordinator, days, kwh)

    assert _spare(coordinator) is None


async def test_a_plan_that_does_not_charge_for_the_load_has_nothing_to_save(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, use_store: Callable[..., Path]
) -> None:
    coordinator = await _home(hass, freezer, 9.0, DATA)
    _use(coordinator, 100, 1.0)

    assert _spare(coordinator) is None
    assert ways_to_save(coordinator) is not None  # the other ways are still found


async def test_a_plan_on_a_price_feed_says_it_though_no_other_way_is_known(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, feed: Feed, tmp_path: Path
) -> None:
    bill = {"total": {"kind": "sum", "of": {"energy": AGILE_BILL["total"], "load": CHARGE}}}
    (tmp_path / "tariffs/ie/p/agile/1.json").write_text(
        layout.dumps_tariff(flat("1", bill=bill)), "utf-8"
    )
    build_store(tmp_path / "tariffs")
    feed.publish(date(2026, 8, 1), date(2026, 11, 15))
    coordinator = await _home(hass, freezer, 5.5, FEED)
    assert ways_to_save(coordinator) is None
    _use(coordinator, 100, 1.0)
    await coordinator.async_read_bill_prices()

    ways = ways_to_save(coordinator)

    assert ways is not None
    assert ([way.kind for way in ways.savings], ways.days) == (["spare_load"], 100)
    assert ways.savings[0].amount == pytest.approx(6.0, abs=0.02)


@pytest.mark.usefixtures("load_plan")
async def test_the_grids_power_sensor_says_the_highest_when_there_is_one(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    assert await async_setup_component(hass, "energy", {})
    coordinator = await _home(hass, freezer, 5.5)
    _use(coordinator, 100, 0.5)
    # 4 kW on one day, and a fault of the sensor on another.
    await _record_power(hass, {40: 4.0, 50: 9000.0}, 120)
    await list_devices(hass, energy_sources=[grid_source(METER, stat_rate=POWER)])
    peak = grid_peak_of(coordinator)
    assert _spare(coordinator).detail["averaged"] is True

    await peak.async_read()

    assert peak.found == Highest(4.0, 119)
    spare = _spare(coordinator)
    assert (spare.detail["highest_kw"], spare.detail["averaged"]) == (4.0, False)
    await list_devices(hass, energy_sources=[grid_source(METER)])
    await peak.async_read()
    assert peak.found is None


def test_an_average_needs_more_room_than_a_reading() -> None:
    assert has_room(4.0, Highest(2.7, 365))
    assert not has_room(4.0, Highest(2.8, 365))
    assert has_room(4.0, Highest(2.0, 365, averaged=True))
    assert not has_room(4.0, Highest(2.1, 365, averaged=True))
    assert not has_room(4.0, Highest(1.0, 89))
