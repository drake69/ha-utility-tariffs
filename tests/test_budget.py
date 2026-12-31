"""A budget for each bill: given on the dashboard, checked against this bill, and gone when unset."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.core import HomeAssistant
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.typing import WebSocketGenerator
from utility_tariffs_lib.tariff import SlotEnergy

from custom_components.utility_tariffs.const import CONF_BUDGET, CONF_IMPORT_ENERGY
from tests.support.fuel import DATA, NOON, coordinator_of, options_of, setup_fuel
from tests.support.meters import METER, set_meter

LEFT = "sensor.electricity_tariff_budget_left_this_bill"


@pytest.fixture
async def client(hass: HomeAssistant, hass_ws_client: WebSocketGenerator) -> Any:
    """Signed in before the clock is moved, as the token would be too old or too new after it."""
    assert await async_setup_component(hass, "http", {})
    return await hass_ws_client(hass)


async def _home(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> MockConfigEntry:
    """A home that bought 0.5 kWh in every half hour of this bill so far."""
    freezer.move_to(NOON)
    set_meter(hass, METER, 100.0)
    data = {**DATA, "tariff": "flat", "area": "all"}
    entry = await setup_fuel(hass, data, options={CONF_IMPORT_ENERGY: METER, "bill_start_day": 1})
    history = coordinator_of(entry).accountant.store.history
    cursor = datetime(2026, 11, 1, tzinfo=timezone.utc)
    while cursor < datetime(2026, 11, 14, tzinfo=timezone.utc):
        end = cursor + timedelta(minutes=30)
        history.record(SlotEnergy({"import": 0.5}), cursor, end)
        cursor = end
    return entry


async def _save(client: Any, entry: MockConfigEntry, amount: float | None) -> dict[str, Any]:
    key = coordinator_of(entry).fuel.key
    await client.send_json_auto_id(
        {"type": "utility_tariffs/budget_save", "key": key, "amount": amount}
    )
    reply: dict[str, Any] = await client.receive_json()
    return reply


async def test_no_budget_means_no_sensor(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, use_store: Callable[..., Path]
) -> None:
    await _home(hass, freezer)

    assert hass.states.get(LEFT) is None


@pytest.mark.parametrize(
    ("amount", "verdict"), [(1.0, "over"), (100.0, "heading_over"), (10000.0, "within")]
)
async def test_a_budget_is_checked_without_a_reload(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, use_store: Callable[..., Path],
    client: Any, amount: float, verdict: str,
) -> None:
    entry = await _home(hass, freezer)
    coordinator = coordinator_of(entry)

    found = (await _save(client, entry, amount))["result"]["budget"]
    await hass.async_block_till_done()

    assert found["verdict"] == verdict
    assert found["heading"] > found["spent"] > 0
    assert found["left"] == pytest.approx(amount - found["heading"], abs=0.01)
    assert coordinator_of(entry) is coordinator
    state = hass.states.get(LEFT)
    assert state is not None
    assert float(state.state) == found["left"]
    assert state.attributes["verdict"] == verdict


async def test_a_budget_taken_away_takes_its_sensor(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, use_store: Callable[..., Path],
    client: Any,
) -> None:
    entry = await _home(hass, freezer)
    await _save(client, entry, 100.0)
    await hass.async_block_till_done()

    gone = await _save(client, entry, None)
    await hass.async_block_till_done()

    assert gone["result"]["budget"] is None
    assert CONF_BUDGET not in options_of(entry)
    assert hass.states.get(LEFT) is None
