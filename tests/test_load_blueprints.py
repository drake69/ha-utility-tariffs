"""The blueprints that run a load in the cheapest hours, on the real price search."""

from __future__ import annotations

import asyncio
import shutil
from collections.abc import AsyncGenerator, Callable
from dataclasses import replace
from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.core import Event, EventStateChangedData, HomeAssistant, callback
from homeassistant.helpers.event import async_track_state_change_event
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import (
    async_fire_time_changed,
    async_mock_service,
)

from tests.helpers import ROOT
from tests.support.fuel import NOON, coordinator_of, setup_fuel

SOURCE = ROOT / "blueprints" / "automation" / "utility_tariffs"
SWITCH = "input_boolean.load"
PLUG = "input_boolean.plug"
LOADED = "input_boolean.loaded"
# The test plan costs 0.15 in the cheap night hours, which start at 23:00, and 0.30 by day.
pytestmark = pytest.mark.usefixtures("use_store")


@pytest.fixture(autouse=True)
async def _stop_automations(hass: HomeAssistant) -> AsyncGenerator[None]:
    """Turn the automation off after each test, so no timer of its own is left."""
    yield
    await hass.services.async_call("automation", "turn_off", {"entity_id": "all"}, blocking=True)
    await hass.async_block_till_done()


@pytest.fixture
def switched(hass: HomeAssistant) -> list[tuple[str, str]]:
    """Every change of the load's switch, as the day and time and the new state."""
    seen: list[tuple[str, str]] = []

    @callback
    def note(event: Event[EventStateChangedData]) -> None:
        old, new = event.data["old_state"], event.data["new_state"]
        if old and new and old.state != new.state:
            seen.append((dt_util.now().strftime("%d %H:%M"), new.state))

    async_track_state_change_event(hass, [SWITCH], note)
    return seen


async def _settle(hass: HomeAssistant) -> None:
    """Let everything that is ready run. `async_block_till_done` would wait for the automation's
    own delays, which last hours on a clock that stands still."""
    for _ in range(60):
        await asyncio.sleep(0)


async def _inline[T](job: Callable[..., T], *args: object) -> T:
    """Run a job on the event loop, so that `_settle` need not wait for a thread."""
    return job(*args)


async def _use(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, name: str, **inputs: object
) -> None:
    freezer.move_to(NOON)
    entry = await setup_fuel(hass)
    target = Path(hass.config.path("blueprints/automation/utility_tariffs"))
    target.mkdir(parents=True, exist_ok=True)
    shutil.copy(SOURCE / name, target / name)
    assert await async_setup_component(hass, "homeassistant", {})
    toggles = {"load": {"initial": True}, "plug": None, "loaded": None}
    assert await async_setup_component(hass, "input_boolean", {"input_boolean": toggles})
    use = {
        "path": f"utility_tariffs/{name}",
        "input": {"tariff": entry.entry_id, **inputs},
    }
    config = {"automation": {"id": "load", "alias": "Load", "use_blueprint": use}}
    assert await async_setup_component(hass, "automation", config)
    await hass.async_block_till_done()
    state = hass.states.get("automation.load")
    assert state is not None and state.state == "on"
    hass.async_add_executor_job = _inline  # type: ignore[method-assign,assignment]


async def _pass(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, until: str, step: int = 5
) -> None:
    """Let the time go by in small steps, so that each timer fires near its own moment."""
    end = datetime.fromisoformat(until)
    while dt_util.utcnow() < end:
        freezer.tick(timedelta(minutes=step))
        async_fire_time_changed(hass, dt_util.utcnow())
        await _settle(hass)


async def _turn(hass: HomeAssistant, entity: str, to: str) -> None:
    await hass.services.async_call(
        "input_boolean", f"turn_{to}", {"entity_id": entity}, blocking=True
    )
    await _settle(hass)


async def test_the_car_waits_for_the_cheap_hours_and_stops_after_the_time_it_needs(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, switched: list[tuple[str, str]]
) -> None:
    await _use(hass, freezer, "charge_car.yaml", plug=PLUG, switch=SWITCH, hours=2)
    await _turn(hass, PLUG, "on")

    await _pass(hass, freezer, "2026-11-15T07:30:00+00:00")

    assert switched == [("14 12:00", "off"), ("14 23:00", "on"), ("15 01:00", "off")]


async def test_a_car_with_too_little_time_charges_at_once_until_it_is_needed(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, switched: list[tuple[str, str]]
) -> None:
    await _use(
        hass, freezer, "charge_car.yaml", plug=PLUG, switch=SWITCH, hours=4, ready_by="14:00:00"
    )
    await _turn(hass, SWITCH, "off")
    await _turn(hass, PLUG, "on")

    await _pass(hass, freezer, "2026-11-14T16:00:00+00:00")

    assert switched[1:] == [("14 12:00", "on"), ("14 14:00", "off")]


@pytest.mark.parametrize(
    ("one_stretch", "expected"),
    [
        (False, [("14 18:00", "on"), ("14 18:30", "off"), ("14 20:00", "on"), ("14 20:30", "off")]),
        (True, [("14 17:30", "on"), ("14 18:30", "off")]),
    ],
)
async def test_the_cheapest_hours_may_be_apart_unless_one_stretch_is_asked_for(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, switched: list[tuple[str, str]],
    one_stretch: bool, expected: list[tuple[str, str]],
) -> None:
    await _use(
        hass, freezer, "charge_car.yaml", plug=PLUG, switch=SWITCH, hours=1, one_stretch=one_stretch
    )
    coordinator = coordinator_of(hass.config_entries.async_entries("utility_tariffs")[0])
    slot, first = coordinator.data.slots[0], dt_util.utcnow()
    starts = [first + timedelta(minutes=30 * n) for n in range(48)]
    coordinator.data = replace(coordinator.data, slots=tuple(
        replace(
            slot, start=start, end=start + timedelta(minutes=30),
            import_price=Decimal("0.10" if start.strftime("%H:%M") in ("18:00", "20:00") else "0.30"),
        )
        for start in starts
    ))
    await _turn(hass, PLUG, "on")

    await _pass(hass, freezer, "2026-11-14T23:00:00+00:00")

    assert switched[1:] == expected


async def test_unplugging_the_car_turns_the_charger_off(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, switched: list[tuple[str, str]]
) -> None:
    await _use(hass, freezer, "charge_car.yaml", plug=PLUG, switch=SWITCH, hours=2)
    await _turn(hass, PLUG, "on")
    await _pass(hass, freezer, "2026-11-14T23:30:00+00:00")

    await _turn(hass, PLUG, "off")
    assert switched[-1] == ("14 23:00", "on")
    await _pass(hass, freezer, "2026-11-14T23:45:00+00:00")

    assert switched[-1] == ("14 23:40", "off")


async def test_a_car_that_was_away_is_charged_again_the_next_night(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, switched: list[tuple[str, str]]
) -> None:
    await _use(hass, freezer, "charge_car.yaml", plug=PLUG, switch=SWITCH, hours=2)
    await _turn(hass, PLUG, "on")
    await _pass(hass, freezer, "2026-11-15T08:00:00+00:00")
    await _turn(hass, PLUG, "off")
    await _pass(hass, freezer, "2026-11-15T08:15:00+00:00")
    await _turn(hass, PLUG, "on")

    await _pass(hass, freezer, "2026-11-16T07:30:00+00:00")

    assert switched[1:] == [
        ("14 23:00", "on"), ("15 01:00", "off"), ("15 23:00", "on"), ("16 01:00", "off"),
    ]


async def test_a_charger_that_reads_unplugged_for_a_moment_is_still_one_charge(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, switched: list[tuple[str, str]]
) -> None:
    await _use(hass, freezer, "charge_car.yaml", plug=PLUG, switch=SWITCH, hours=2)
    await _turn(hass, PLUG, "on")
    for moment in ("2026-11-14T23:30:00+00:00", "2026-11-15T03:00:00+00:00"):
        await _pass(hass, freezer, moment)
        await _turn(hass, PLUG, "off")
        await _pass(hass, freezer, f"{moment[:14]}{int(moment[14:16]) + 5:02}:00+00:00")
        await _turn(hass, PLUG, "on")

    await _pass(hass, freezer, "2026-11-15T07:30:00+00:00")

    assert switched == [("14 12:00", "off"), ("14 23:00", "on"), ("15 01:00", "off")]

async def test_a_charger_that_reports_words_and_drops_out_is_still_one_charge(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, switched: list[tuple[str, str]]
) -> None:
    plug = "sensor.charger"
    hass.states.async_set(plug, "EV Disconnected")
    await _use(hass, freezer, "charge_car.yaml", plug=plug, switch=SWITCH, hours=2)
    hass.states.async_set(plug, "EV Connected")
    await _settle(hass)
    await _pass(hass, freezer, "2026-11-14T23:30:00+00:00")
    for state in ("Charging", "unavailable", "Charging"):
        hass.states.async_set(plug, state)
        await _settle(hass)
    await _pass(hass, freezer, "2026-11-15T02:00:00+00:00")
    for state in ("unavailable", "EV Connected"):
        hass.states.async_set(plug, state)
        await _settle(hass)
    await _pass(hass, freezer, "2026-11-15T07:30:00+00:00")

    assert switched == [("14 12:00", "off"), ("14 23:00", "on"), ("15 01:00", "off")]


async def test_a_restart_with_the_car_plugged_in_plans_again(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, switched: list[tuple[str, str]]
) -> None:
    hass.states.async_set("binary_sensor.plug", "on")
    await _use(
        hass, freezer, "charge_car.yaml", plug="binary_sensor.plug", switch=SWITCH, hours=2
    )
    hass.bus.async_fire("automation_reloaded")
    await _settle(hass)

    await _pass(hass, freezer, "2026-11-14T23:30:00+00:00")

    assert switched == [("14 12:00", "off"), ("14 23:00", "on")]


async def test_with_no_prices_the_car_charges_at_the_last_moment_that_fits(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, switched: list[tuple[str, str]]
) -> None:
    await _use(hass, freezer, "charge_car.yaml", plug=PLUG, switch=SWITCH, hours=2)
    async_mock_service(
        hass, "utility_tariffs", "find_cheapest_slots", response={"found": False}
    )
    await _turn(hass, PLUG, "on")

    await _pass(hass, freezer, "2026-11-15T07:30:00+00:00")

    assert switched == [("14 12:00", "off"), ("15 05:00", "on"), ("15 07:00", "off")]


@pytest.mark.parametrize("state", ["unavailable", "on"])
async def test_a_switch_that_did_not_take_the_command_gets_it_again(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, state: str
) -> None:
    switch = "switch.charger"
    hass.states.async_set(switch, state)
    told = async_mock_service(hass, "test", "halt")
    await _use(
        hass, freezer, "charge_car.yaml", plug=PLUG, switch=switch, hours=2,
        stop_actions=[{"action": "test.halt"}],
    )
    calls = async_mock_service(hass, "homeassistant", "turn_off")
    await _turn(hass, PLUG, "on")
    assert len(calls) == 1

    await _pass(hass, freezer, "2026-11-14T12:20:00+00:00")
    assert len(calls) > 1
    hass.states.async_set(switch, "off")
    await _pass(hass, freezer, "2026-11-14T12:30:00+00:00")
    sent = len(calls)
    await _pass(hass, freezer, "2026-11-14T13:00:00+00:00")

    assert len(calls) == sent
    assert len(told) == 1


async def test_a_switch_that_will_not_turn_off_at_the_end_is_told_again(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    switch = "switch.charger"
    hass.states.async_set(switch, "on")
    await _use(
        hass, freezer, "charge_car.yaml", plug=PLUG, switch=switch, hours=1, ready_by="13:00:00"
    )
    async_mock_service(hass, "homeassistant", "turn_on")
    calls = async_mock_service(hass, "homeassistant", "turn_off")
    await _turn(hass, PLUG, "on")

    await _pass(hass, freezer, "2026-11-14T15:00:00+00:00")

    assert len(calls) == 12


@pytest.mark.parametrize(
    ("car_done", "expected"),
    [
        ("2026-11-15T01:00:00+00:00", [("15 01:00", "on"), ("15 02:00", "off")]),
        (None, [("15 06:00", "on"), ("15 07:00", "off")]),
    ],
)
async def test_the_water_waits_for_the_car_until_the_last_moment_that_fits(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, switched: list[tuple[str, str]],
    car_done: str | None, expected: list[tuple[str, str]],
) -> None:
    await _use(hass, freezer, "heat_water.yaml", switch=SWITCH, hours=1, busy=[PLUG])
    await _turn(hass, PLUG, "on")
    if car_done:
        await _pass(hass, freezer, car_done)
        await _turn(hass, PLUG, "off")

    await _pass(hass, freezer, "2026-11-15T07:30:00+00:00")

    assert switched == [("14 21:00", "off"), *expected]


async def test_the_water_is_heated_every_night_in_the_cheap_hours(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, switched: list[tuple[str, str]]
) -> None:
    await _use(hass, freezer, "heat_water.yaml", switch=SWITCH, hours=1.5)

    await _pass(hass, freezer, "2026-11-16T07:30:00+00:00")

    assert switched == [
        ("14 21:00", "off"),
        ("14 23:00", "on"), ("15 00:30", "off"),
        ("15 23:00", "on"), ("16 00:30", "off"),
    ]


async def test_the_water_is_left_alone_after_a_restart_outside_its_hours(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, switched: list[tuple[str, str]]
) -> None:
    await _use(hass, freezer, "heat_water.yaml", switch=SWITCH, hours=1)

    hass.bus.async_fire("automation_reloaded")
    await _pass(hass, freezer, "2026-11-14T20:00:00+00:00")

    assert switched == []


async def test_a_heater_with_no_switch_runs_the_extra_actions(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    starts, stops = async_mock_service(hass, "test", "go"), async_mock_service(hass, "test", "halt")
    await _use(
        hass, freezer, "heat_water.yaml", hours=1, one_stretch=True,
        start_actions=[{"action": "test.go"}], stop_actions=[{"action": "test.halt"}],
    )

    await _pass(hass, freezer, "2026-11-14T23:30:00+00:00")
    assert (len(starts), len(stops)) == (1, 1)
    await _pass(hass, freezer, "2026-11-15T07:30:00+00:00")
    assert (len(starts), len(stops)) == (1, 2)


async def _appliance(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, **inputs: object
) -> tuple[list, list]:
    starts = async_mock_service(hass, "test", "start")
    told = async_mock_service(hass, "test", "tell")
    await _use(
        hass, freezer, "run_appliance.yaml", loaded=LOADED,
        start_actions=[{"action": "test.start"}],
        planned_actions=[{"action": "test.tell", "data": {"text": "{{ message }}"}}],
        **inputs,
    )
    return starts, told


async def test_the_appliance_starts_once_in_the_cheapest_window_and_resets_the_toggle(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    starts, told = await _appliance(hass, freezer)
    await _turn(hass, LOADED, "on")
    assert [call.data["text"] for call in told] == ["The cheapest time to run it is 23:00."]

    await _pass(hass, freezer, "2026-11-14T22:55:00+00:00")
    assert not starts
    await _pass(hass, freezer, "2026-11-15T07:30:00+00:00")

    assert (len(starts), len(told)) == (1, 1)
    assert hass.states.is_state(LOADED, "off")


async def test_turning_the_toggle_off_cancels_the_appliance(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    starts, _ = await _appliance(hass, freezer)
    await _turn(hass, LOADED, "on")
    await _pass(hass, freezer, "2026-11-14T13:00:00+00:00")
    await _turn(hass, LOADED, "off")

    await _pass(hass, freezer, "2026-11-15T07:30:00+00:00")

    assert not starts


async def test_an_appliance_that_cannot_finish_in_time_uses_the_next_day(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    starts, _ = await _appliance(hass, freezer, finish_by="13:00:00")
    await _turn(hass, LOADED, "on")

    await _pass(hass, freezer, "2026-11-14T22:55:00+00:00")
    assert not starts
    await _pass(hass, freezer, "2026-11-14T23:05:00+00:00")
    assert len(starts) == 1


async def test_with_no_prices_the_appliance_still_finishes_in_time(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    starts, told = await _appliance(hass, freezer)
    async_mock_service(hass, "utility_tariffs", "find_window", response={"found": False})
    await _turn(hass, LOADED, "on")

    await _pass(hass, freezer, "2026-11-15T04:55:00+00:00")
    assert not starts
    await _pass(hass, freezer, "2026-11-15T05:05:00+00:00")
    assert (len(starts), len(told)) == (1, 0)


async def test_a_loaded_appliance_is_planned_again_when_home_assistant_starts(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    hass.states.async_set("binary_sensor.remote_start", "on")
    starts = async_mock_service(hass, "test", "start")
    await _use(
        hass, freezer, "run_appliance.yaml", loaded="binary_sensor.remote_start",
        start_actions=[{"action": "test.start"}],
    )
    hass.bus.async_fire("automation_reloaded")
    await _settle(hass)

    await _pass(hass, freezer, "2026-11-15T07:30:00+00:00")

    assert len(starts) == 1
