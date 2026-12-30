"""The sensors for what each device cost: off until turned on, and following the list."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import async_fire_time_changed
from utility_tariffs_lib.tariff import SlotEnergy

from custom_components.utility_tariffs.const import CONF_HOUSE_ENERGY, CONF_IMPORT_ENERGY
from custom_components.utility_tariffs.device_commands import WS_RUNS
from custom_components.utility_tariffs.device_prefs import DeviceList
from tests.support.devices import (
    HEATER,
    OVEN,
    list_devices,
    record_hours,
    record_minutes,
    show_sensor,
)
from tests.support.fuel import DATA, NOON, coordinator_of, setup_fuel
from tests.support.meters import HOUSE, METER, set_meter

METERS = {CONF_IMPORT_ENERGY: METER, CONF_HOUSE_ENERGY: HOUSE}
MORNING = datetime(2026, 11, 14, 8, tzinfo=timezone.utc)
KINDS = ("today", "bill", "last_run")


@pytest.fixture(autouse=True)
def _enable_custom_integrations(recorder_mock: object, enable_custom_integrations: None) -> None:
    """Start the recorder before `hass`."""


async def _later(hass: HomeAssistant, freezer: FrozenDateTimeFactory, minutes: int = 0) -> None:
    """Let the time pass, and the reading that waits a moment take place."""
    for step in (timedelta(minutes=minutes), timedelta(seconds=5)):
        freezer.tick(step)
        async_fire_time_changed(hass)
        await hass.async_block_till_done(wait_background_tasks=True)


def _rows(hass: HomeAssistant) -> dict[str, er.RegistryEntry]:
    [entry] = hass.config_entries.async_entries("utility_tariffs")
    rows = er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id)
    return {
        row.unique_id.split("device_cost:")[1]: row for row in rows
        if "device_cost:" in row.unique_id
    }


@pytest.fixture
async def oven(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, use_store: Callable[..., Path]
) -> Any:
    """A home whose oven used 1.5 kWh from 08:00 to 08:30 today, while the home used 3."""
    freezer.move_to(NOON)
    for entity_id in METERS.values():
        set_meter(hass, entity_id, 100.0)
    show_sensor(hass, OVEN, "Oven")
    show_sensor(hass, HEATER, "Heater")
    await list_devices(hass, {"stat_consumption": OVEN, "name": "Big oven"})
    await record_minutes(hass, OVEN, MORNING - timedelta(hours=2), [0.0] * 24 + [0.25] * 6 + [0.0])
    await record_hours(hass, OVEN, MORNING, [1.5, 0.0])
    coordinator = coordinator_of(await setup_fuel(hass, DATA, METERS))
    coordinator.accountant.store.record(
        SlotEnergy(flows={"import": 3.0}, loads={"house": 3.0}),
        MORNING, MORNING + timedelta(minutes=30),
    )
    coordinator.async_update_listeners()
    await _later(hass, freezer)
    return coordinator


async def _turn_on(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> dict[str, str]:
    """Turn the oven's sensors on, as a user does, and give their ids by what they show."""
    registry, ids = er.async_get(hass), {}
    for kind in KINDS:
        ids[kind] = _rows(hass)[f"{OVEN}:{kind}"].entity_id
        registry.async_update_entity(ids[kind], disabled_by=None)
    [entry] = hass.config_entries.async_entries("utility_tariffs")
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    await _later(hass, freezer)
    return ids


async def test_each_device_has_three_sensors_that_are_off(
    hass: HomeAssistant, oven: Any
) -> None:
    rows = _rows(hass)

    assert set(rows) == {f"{OVEN}:{kind}" for kind in KINDS}
    assert {row.disabled_by for row in rows.values()} == {er.RegistryEntryDisabler.INTEGRATION}
    assert rows[f"{OVEN}:today"].original_name == "Big oven cost, today"


async def test_sensors_turned_on_show_what_the_card_shows(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, oven: Any
) -> None:
    ids = await _turn_on(hass, freezer)

    today, bill, run = (hass.states.get(ids[kind]) for kind in KINDS)

    assert float(today.state) == pytest.approx(0.45)  # half of what the home used, at 0.30
    assert today.attributes["kwh"] == pytest.approx(1.5)
    assert today.attributes["last_reset"] == "2026-11-14T00:00:00+00:00"
    assert today.attributes["state_class"] == "total"
    assert float(bill.state) == pytest.approx(0.45)
    assert bill.attributes["last_reset"] == "2026-11-01T00:00:00+00:00"
    assert float(run.state) == pytest.approx(0.45)
    assert run.attributes["started"] == "2026-11-14T08:00:00+00:00"
    assert (run.attributes["minutes"], run.attributes["runs_in_10_days"]) == (30, 1)
    assert run.attributes["average_cost"] == pytest.approx(0.45)


async def test_a_device_added_later_gets_its_sensors_and_a_removed_one_loses_them(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, oven: Any
) -> None:
    ids = await _turn_on(hass, freezer)
    await list_devices(hass, {"stat_consumption": HEATER})

    await _later(hass, freezer, minutes=10)

    assert set(_rows(hass)) == {f"{HEATER}:{kind}" for kind in KINDS}
    assert hass.states.get(ids["today"]) is None


async def test_a_new_name_reaches_the_sensors_and_keeps_their_ids(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, oven: Any
) -> None:
    ids = await _turn_on(hass, freezer)
    await list_devices(hass, {"stat_consumption": OVEN, "name": "Kitchen oven"})

    await _later(hass, freezer, minutes=10)

    state = hass.states.get(ids["today"])
    assert "Kitchen oven cost, today" in state.attributes["friendly_name"]
    assert float(state.state) == pytest.approx(0.45)


async def test_a_hidden_device_has_no_cost_until_it_is_shown_again(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, oven: Any
) -> None:
    ids = await _turn_on(hass, freezer)
    await DeviceList(hass).hide(OVEN, hidden=True)
    await _later(hass, freezer, minutes=10)
    assert hass.states.get(ids["today"]).state == "unavailable"

    await DeviceList(hass).hide(OVEN, hidden=False)
    await _later(hass, freezer, minutes=10)
    assert float(hass.states.get(ids["today"]).state) == pytest.approx(0.45)


async def test_a_device_that_never_ran_has_no_last_run(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, oven: Any
) -> None:
    await list_devices(hass, {"stat_consumption": HEATER})
    await _later(hass, freezer, minutes=10)
    registry = er.async_get(hass)
    ids = [_rows(hass)[f"{HEATER}:{kind}"].entity_id for kind in KINDS]
    for entity_id in ids:
        registry.async_update_entity(entity_id, disabled_by=None)
    [entry] = hass.config_entries.async_entries("utility_tariffs")
    await hass.config_entries.async_reload(entry.entry_id)
    await _later(hass, freezer)

    assert hass.states.get(ids[2]).state == "unknown"


class _Connection:
    """Keeps what a command answered."""

    def __init__(self) -> None:
        self.answers: list[Any] = []

    def send_result(self, _asked: int, result: Any) -> None:
        self.answers.append(result)

    def send_error(self, _asked: int, code: str, _message: str) -> None:
        self.answers.append(code)


async def test_the_card_is_told_the_last_runs(hass: HomeAssistant, oven: Any) -> None:
    key, connection = oven.fuel.key, _Connection()

    for asked in ({"key": key, "device": OVEN}, {"key": key, "device": HEATER},
                  {"key": "other", "device": OVEN}):
        hass.data["websocket_api"][WS_RUNS][0](
            hass, connection, {"id": 1, "type": WS_RUNS, **asked}
        )
        await hass.async_block_till_done(wait_background_tasks=True)

    assert connection.answers == [
        [{
            "start": "2026-11-14T08:00:00+00:00", "end": "2026-11-14T08:30:00+00:00",
            "kwh": 1.5, "cost": 0.45,
        }],
        [], "not_found",
    ]
