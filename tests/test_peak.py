"""The warning before a peak raises the bill, on a plan that charges for the highest power."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.core import HomeAssistant, State
from homeassistant.helpers import entity_registry as er
from utility_tariffs_lib.tariffstore import folder_reader

from custom_components.utility_tariffs.const import (
    CONF_BILL_MONTHS,
    CONF_IMPORT_ENERGY,
    CONF_PEAK_LIMIT,
)
from custom_components.utility_tariffs.meter import RiseTracker
from tests.support.building import build_store
from tests.support.fixtures import flat, write_store
from tests.support.fuel import DATA, NOON, coordinator_of, options_of, setup_fuel
from tests.support.meters import METER, book_import, pass_minute, set_meter

WARNING = "binary_sensor.electricity_tariff_peak_demand_warning"
PEAK = "sensor.electricity_tariff_peak_demand_this_bill_period"
LIMIT = "number.electricity_tariff_peak_demand_limit"
PLAN = {**DATA, "tariff": "peaky", "area": "all"}


def _bill(charge: dict[str, Any]) -> dict[str, Any]:
    of = {"energy": {"kind": "energy_by_band", "round_bands": True}, "peak": charge}
    return {"total": {"kind": "sum", "of": of}}


# 10 a kW a month on the highest half hour
DEMAND = _bill({"kind": "demand", "window": "peak", "price": "10"})
STEPS = _bill({"kind": "capacity_steps", "window": "peak",
               "steps": {"a": {"upto_kw": "2", "price": "100"}, "b": {"price": "300"}}})


@pytest.fixture
def follow(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, use_store: Callable[..., Path],
    tmp_path: Path,
) -> Callable[..., Any]:
    async def _follow(
        bill: dict[str, Any], data: dict[str, str] = PLAN, **options: Any
    ) -> Any:
        folder = write_store(tmp_path / "peak", {
            "p/peaky/1.json": flat(bill=bill, component="network"),
            "p/energy/1.json": flat(name="Energy", component="supply"),
        })
        build_store(folder)
        use_store(folder_reader(folder))
        freezer.move_to(NOON)
        set_meter(hass, METER, 100.0)
        return await setup_fuel(hass, data, options={CONF_IMPORT_ENERGY: METER, **options})

    return _follow


def _state(hass: HomeAssistant, entity_id: str) -> State:
    state = hass.states.get(entity_id)
    assert state is not None, entity_id
    return state


async def _draw(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, kw: float, minutes: int = 3
) -> None:
    """Draw steady power for some minutes, as a meter read each minute shows it."""
    state = hass.states.get(METER)
    assert state is not None
    start = float(state.state)
    for minute in range(1, minutes + 1):
        set_meter(hass, METER, round(start + kw / 60 * minute, 6))
        await pass_minute(hass, freezer)


async def test_it_warns_while_heading_for_a_new_peak(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, follow: Callable[..., Any]
) -> None:
    entry = await follow(DEMAND)
    book_import(coordinator_of(entry).accountant, 1.5, 18, day=10)  # 3 kW

    await _draw(hass, freezer, kw=6)

    state = _state(hass, WARNING)
    assert state.state == "on"
    assert state.attributes["heading_for_kw"] == pytest.approx(6, abs=0.05)
    assert state.attributes["raises_bill_above_kw"] == 3.0
    assert state.attributes["extra_cost"] == pytest.approx(30, abs=0.5)
    assert state.attributes["stay_under_kw"] == pytest.approx(2.67, abs=0.02)
    assert state.attributes["interval_end"] == "2026-11-14T12:30:00+00:00"
    assert float(_state(hass, PEAK).state) == 3.0


async def test_it_is_quiet_under_the_peak_already_set(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, follow: Callable[..., Any]
) -> None:
    entry = await follow(DEMAND)
    book_import(coordinator_of(entry).accountant, 1.5, 18, day=10)

    await _draw(hass, freezer, kw=2)

    assert _state(hass, WARNING).state == "off"
    assert _state(hass, WARNING).attributes["extra_cost"] == 0


async def test_it_turns_off_when_the_load_stops(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, follow: Callable[..., Any]
) -> None:
    entry = await follow(DEMAND)
    book_import(coordinator_of(entry).accountant, 1.5, 18, day=10)
    await _draw(hass, freezer, kw=6)

    for _ in range(6):  # the meter stands still, so no energy is booked
        await pass_minute(hass, freezer)

    assert _state(hass, WARNING).state == "off"


async def test_a_step_charge_warns_only_when_a_step_is_crossed(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, follow: Callable[..., Any]
) -> None:
    await follow(STEPS)

    await _draw(hass, freezer, kw=1.8)
    assert _state(hass, WARNING).state == "off"

    await _draw(hass, freezer, kw=9, minutes=6)
    state = _state(hass, WARNING)
    assert state.state == "on" and state.attributes["extra_cost"] == 200
    assert state.attributes["interval_end"] == "2026-11-14T13:00:00+00:00"


async def test_the_limit_keeps_the_warning_off_for_a_peak_that_is_accepted(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, follow: Callable[..., Any]
) -> None:
    entry = await follow(DEMAND)
    await _draw(hass, freezer, kw=6)
    assert _state(hass, WARNING).state == "on"

    await hass.services.async_call(
        "number", "set_value", {"entity_id": LIMIT, "value": 7}, blocking=True
    )

    state = _state(hass, WARNING)
    assert state.state == "off"
    assert options_of(entry)[CONF_PEAK_LIMIT] == 7
    assert state.attributes["stay_under_kw"] > 7  # the first minutes were below it


async def test_a_plan_with_no_peak_charge_has_none_of_it(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, use_store: Callable[..., Path]
) -> None:
    freezer.move_to(NOON)
    set_meter(hass, METER, 100.0)
    registry = er.async_get(hass)
    left = registry.async_get_or_create(
        "binary_sensor", "utility_tariffs", "IE/p/plan/urban_peak_demand_warning"
    )

    await setup_fuel(hass, options={CONF_IMPORT_ENERGY: METER})

    assert registry.async_get(left.entity_id) is None  # left by a plan that had the charge
    assert not [i for i in hass.states.async_entity_ids() if "peak_demand" in i]


async def test_the_network_plan_of_a_pair_is_watched(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, follow: Callable[..., Any]
) -> None:
    pair = {**PLAN, "supply_provider": "p", "supply_tariff": "energy", "supply_area": "all"}
    await follow(DEMAND, pair)

    await _draw(hass, freezer, kw=6)

    assert _state(hass, WARNING).state == "on"


async def test_a_step_charge_on_a_two_month_bill_is_unknown(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, follow: Callable[..., Any]
) -> None:
    await follow(STEPS, **{CONF_BILL_MONTHS: 2})

    assert _state(hass, WARNING).state == "unknown"


def test_a_meter_that_reports_once_is_not_a_burst_of_power() -> None:
    tracker = RiseTracker()
    start = datetime(2026, 11, 14, 12, tzinfo=timezone.utc)
    for minute, value in enumerate((100.0, 100.0, 101.5, 101.5)):
        tracker.update(value, start + timedelta(minutes=minute))

    assert tracker.power_kw() == pytest.approx(30)
    assert tracker.steady_power_kw() is None
