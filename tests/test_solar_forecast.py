"""The solar energy to spare, from another integration's forecast, on a real Home Assistant."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.components.energy.data import async_get_manager
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    MockModule,
    async_fire_time_changed,
    mock_integration,
    mock_platform,
)
from utility_tariffs_lib.tariff import SlotEnergy

from custom_components.utility_tariffs.const import (
    CONF_BATTERY_CAPACITY,
    CONF_BATTERY_SOC,
    CONF_EXPORT_ENERGY,
    CONF_HOUSE_ENERGY,
    CONF_IMPORT_ENERGY,
    DOMAIN,
)
from custom_components.utility_tariffs.solar_forecast import SolarSetup, setup_of
from custom_components.utility_tariffs.tile import build_tiles
from tests.support.devices import record_hours
from tests.support.fuel import NOON, coordinator_of, setup_fuel, state_of
from tests.support.meters import HOUSE, METER, set_meter

PANELS = "sensor.panels"
SOLD = "sensor.meter_out"
CHARGE = "sensor.battery_charge"
TODAY = datetime(2026, 11, 14, tzinfo=timezone.utc)
HOUSE_METERS = {CONF_IMPORT_ENERGY: METER, CONF_HOUSE_ENERGY: HOUSE}
# 2.4 kWh in the hour from noon, 1.4 the next, and a bright noon tomorrow.
FORECAST = {
    "2026-11-14T12:00:00+00:00": 2400, "2026-11-14T13:00:00+00:00": 1400,
    "2026-11-15T12:00:00+00:00": 4400,
}


@pytest.fixture(autouse=True)
def _enable_custom_integrations(recorder_mock: object, enable_custom_integrations: None) -> None:
    """Start the recorder before `hass`."""


class Sunny:
    """A solar forecast integration, and what it answers."""

    def __init__(self) -> None:
        self.hours: dict[str, float] | None = dict(FORECAST)
        self.fails = False

    async def read(self, _hass: HomeAssistant, _entry_id: str) -> dict[str, Any] | None:
        if self.fails:
            raise AttributeError("runtime_data")
        return None if self.hours is None else {"wh_hours": self.hours}


@pytest.fixture
async def sunny(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> Sunny:
    """The forecast of the panels, chosen on the Energy dashboard."""
    freezer.move_to(NOON)
    forecast = Sunny()
    mock_integration(hass, MockModule("sunny"))
    mock_platform(hass, "sunny.energy", SimpleNamespace(async_get_solar_forecast=forecast.read))
    entry = MockConfigEntry(domain="sunny")
    entry.add_to_hass(hass)
    hass.config.components.add("sunny")
    assert await async_setup_component(hass, "energy", {})
    await _choose(hass, [entry.entry_id])
    return forecast


async def _choose(hass: HomeAssistant, forecasts: list[str] | None) -> None:
    manager = await async_get_manager(hass)
    await manager.async_update({"energy_sources": [{
        "type": "solar", "stat_energy_from": PANELS, "config_entry_solar_forecast": forecasts,
    }]})


async def _follow(hass: HomeAssistant, days: int = 3, **options: Any) -> MockConfigEntry:
    """A home that uses 0.2 kWh each half hour, recorded for some whole days."""
    for meter in (METER, HOUSE):
        set_meter(hass, meter, 100.0)
    entry = await setup_fuel(hass, options={**HOUSE_METERS, **options})
    store = coordinator_of(entry).accountant.store
    for half in range(days * 48):
        start = TODAY - timedelta(minutes=30) * (half + 1)
        store.record(SlotEnergy(loads={"house": 0.2}), start, start + timedelta(minutes=30))
    await _read(hass, entry)
    return entry


async def _read(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    coordinator_of(entry).async_update_listeners()
    await hass.async_block_till_done(wait_background_tasks=True)


async def test_what_is_to_spare_is_the_forecast_less_the_usual_use(
    hass: HomeAssistant, use_store: Callable[..., Path], sunny: Sunny
) -> None:
    await _follow(hass)

    # 1.2 and 0.7 kWh a half hour today and 2.2 tomorrow, each less 0.2.
    assert float(state_of(hass, "solar_surplus_left_today")) == 3.0
    assert float(state_of(hass, "solar_surplus_tomorrow")) == 4.0
    assert float(state_of(hass, "solar_surplus_expected_now")) == 2.0  # kW
    assert state_of(hass, "solar_surplus_level") == "high"
    assert state_of(hass, "solar_surplus_start") == "2026-11-14T12:00:00+00:00"
    assert state_of(hass, "solar_surplus_end") == "2026-11-14T14:00:00+00:00"
    active = hass.states.get("binary_sensor.electricity_tariff_solar_surplus_expected")
    assert active is not None and active.state == "on"
    today = hass.states.get("sensor.electricity_tariff_solar_surplus_left_today")
    assert today is not None
    assert today.attributes["forecast"][0] == {
        "start": "2026-11-14T12:00:00+00:00", "solar_kwh": 1.2, "used_kwh": 0.2, "spare_kwh": 1.0,
    }


async def test_a_battery_with_room_takes_it_first(
    hass: HomeAssistant, use_store: Callable[..., Path], sunny: Sunny
) -> None:
    hass.states.async_set(CHARGE, "80")

    await _follow(hass, **{CONF_BATTERY_SOC: CHARGE, CONF_BATTERY_CAPACITY: 10})

    assert float(state_of(hass, "solar_surplus_left_today")) == 1.0


async def test_the_advice_weighs_using_it_against_selling_it(
    hass: HomeAssistant, use_store: Callable[..., Path], sunny: Sunny
) -> None:
    await _follow(hass)

    advice = hass.states.get("sensor.electricity_tariff_solar_surplus_advice")
    assert advice is not None
    assert advice.state == ("use_now" if advice.attributes["gain_per_kwh_used"] > 0 else "sell")
    assert advice.attributes["gain_per_kwh_used"] == pytest.approx(
        advice.attributes["cheapest_to_buy"] - advice.attributes["sold_for"]
    )


async def test_too_few_days_say_so_and_guess_nothing(
    hass: HomeAssistant, use_store: Callable[..., Path], sunny: Sunny
) -> None:
    entry = await _follow(hass, days=2)

    assert state_of(hass, "solar_surplus_left_today") == "unknown"
    [tile] = (await build_tiles(hass))["tiles"]
    assert tile["solar"] == {"waiting": True}
    assert "from_solar_kwh" not in tile["best_times"][0]
    answer = await hass.services.async_call(
        DOMAIN, "get_solar_surplus",
        {"config_entry_id": entry.entry_id, "energy": 1, "duration": "01:00:00"},
        blocking=True, return_response=True,
    )
    assert answer == {"waiting": True}


async def test_the_card_and_the_action_place_a_job_in_the_sun(
    hass: HomeAssistant, use_store: Callable[..., Path], sunny: Sunny
) -> None:
    entry = await _follow(hass)

    [tile] = (await build_tiles(hass))["tiles"]
    assert tile["solar"]["left_today"] == 3.0
    assert tile["solar"]["next"]["kwh"] == 3.0
    washing = next(job for job in tile["best_times"] if job["job"] == "washing_machine")
    assert washing["from_solar_kwh"] == 1.0
    answer: Any = await hass.services.async_call(
        DOMAIN, "get_solar_surplus",
        {"config_entry_id": entry.entry_id, "energy": 2, "duration": "01:00:00"},
        blocking=True, return_response=True,
    )
    assert answer["best_time"]["start"] == "2026-11-14T12:00:00+00:00"
    assert answer["best_time"]["from_solar_kwh"] == 2.0


async def test_a_home_with_no_house_meter_reads_what_its_panels_made(
    hass: HomeAssistant, use_store: Callable[..., Path], sunny: Sunny
) -> None:
    first = TODAY - timedelta(days=3)
    await record_hours(hass, PANELS, first, [0.6] * 72)
    set_meter(hass, METER, 100.0)
    set_meter(hass, SOLD, 10.0)
    entry = await setup_fuel(hass, options={CONF_IMPORT_ENERGY: METER, CONF_EXPORT_ENERGY: SOLD})
    store = coordinator_of(entry).accountant.store
    for half in range(3 * 48):
        start = first + timedelta(minutes=30) * half
        flows = {"import": 0.1, "export": 0.2}
        store.record(SlotEnergy(flows=flows), start, start + timedelta(minutes=30))
    await _read(hass, entry)

    # Bought 0.1 and made 0.3, less 0.2 sold: the home uses 0.2 a half hour.
    assert float(state_of(hass, "solar_surplus_left_today")) == 3.0


async def test_the_last_forecast_stays_while_its_service_is_away(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, use_store: Callable[..., Path],
    sunny: Sunny,
) -> None:
    await _follow(hass)
    sunny.fails = True
    freezer.tick(timedelta(minutes=16))
    async_fire_time_changed(hass)
    await hass.async_block_till_done(wait_background_tasks=True)

    assert float(state_of(hass, "solar_surplus_left_today")) == 3.0


async def test_the_sensors_come_when_a_forecast_is_chosen_later(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, use_store: Callable[..., Path],
    sunny: Sunny,
) -> None:
    [forecast] = hass.config_entries.async_entries("sunny")
    await _choose(hass, None)
    entry = await _follow(hass)
    assert hass.states.get("sensor.electricity_tariff_solar_surplus_level") is None
    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(
            DOMAIN, "get_solar_surplus", {"config_entry_id": entry.entry_id},
            blocking=True, return_response=True,
        )

    await _choose(hass, [forecast.entry_id])
    freezer.tick(timedelta(minutes=16))
    async_fire_time_changed(hass)
    await hass.async_block_till_done(wait_background_tasks=True)

    assert state_of(hass, "solar_surplus_level") == "high"


def test_the_panels_are_read_from_the_settings_of_2027_1_too() -> None:
    old = {"type": "solar", "stat_energy_from": PANELS, "config_entry_solar_forecast": ["one"]}
    new = {**old, "resource": "electricity", "type": "production"}
    battery = {"resource": "electricity", "type": "storage", "stat_energy_from": "sensor.b"}

    assert setup_of([new, battery]) == setup_of([old]) == SolarSetup((PANELS,), ("one",))
    assert setup_of([old, {**old, "config_entry_solar_forecast": None}]) == setup_of([old])
