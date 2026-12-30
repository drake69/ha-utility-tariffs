"""The day solar and a battery are forecast to have paid for themselves."""

from __future__ import annotations

from collections.abc import Callable
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.core import HomeAssistant
from utility_tariffs_lib.tariff import SlotEnergy

from custom_components.utility_tariffs import payback_sensor
from custom_components.utility_tariffs.const import (
    CONF_BATTERY_CHARGE_ENERGY,
    CONF_BATTERY_DISCHARGE_ENERGY,
    CONF_HOUSE_ENERGY,
    CONF_IMPORT_ENERGY,
)
from custom_components.utility_tariffs.payback import Equipment, payback
from tests.options_support import configure, open_menu
from tests.support.fuel import NOON, coordinator_of, options_of, setup_fuel
from tests.support.meters import HOUSE, METER, set_meter

SOLAR = "sensor.electricity_tariff_solar_pays_for_itself"
BATTERY = "sensor.electricity_tariff_battery_pays_for_itself"
TODAY = date(2026, 11, 14)
INSTALLED = {"solar_cost": 5000.0, "solar_installed_on": "2024-11-14"}
BATTERY_SET = {
    "battery_cost": 1000.0, "battery_installed_on": "2025-01-01",
    CONF_BATTERY_DISCHARGE_ENERGY: "sensor.battery_out",
    CONF_BATTERY_CHARGE_ENERGY: "sensor.battery_in",
}


async def _home(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, days: int, **options: Any
) -> Any:
    """A home with *days* whole days recorded. Each day it uses 4 kWh by day, at 0.30: 1 kWh bought,
    1 kWh from a battery filled at night, at 0.15, and 2 kWh straight from solar."""
    freezer.move_to(NOON)
    set_meter(hass, METER, 100.0)
    set_meter(hass, HOUSE, 50.0)
    entry = await setup_fuel(
        hass, options={CONF_IMPORT_ENERGY: METER, CONF_HOUSE_ENERGY: HOUSE, **options}
    )
    coordinator = coordinator_of(entry)
    history = coordinator.accountant.store.history
    for back in range(1, days + 1):
        day = datetime(2026, 11, 14, tzinfo=timezone.utc) - timedelta(days=back)
        for hour, energy in (
            (2, SlotEnergy({"import": 1.0, "battery_charge": 1.0})),
            (12, SlotEnergy({"import": 1.0, "battery_discharge": 1.0}, {"house": 4.0})),
        ):
            start = day.replace(hour=hour)
            history.record(energy, start, start + timedelta(minutes=30))
    coordinator.async_update_listeners()
    await hass.async_block_till_done(wait_background_tasks=True)
    return entry


def test_the_day_is_the_cost_over_what_a_year_saves() -> None:
    found = payback(Equipment(Decimal(3650), date(2024, 11, 14)), Decimal(365), TODAY)

    assert found.years == 10.0
    assert found.day == date(2024, 11, 14) + timedelta(days=3650)
    assert found.saved == Decimal(730)


@pytest.mark.parametrize("yearly", ["0", "-20", "1"])
def test_equipment_that_never_pays_back_has_no_day(yearly: str) -> None:
    found = payback(Equipment(Decimal(5000), date(2024, 11, 14)), Decimal(yearly), TODAY)

    assert found.day is None
    assert found.years is None


async def test_solar_alone_is_credited_with_the_whole_saving(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, use_store: Callable[..., Path]
) -> None:
    await _home(hass, freezer, 365, **INSTALLED)

    state = hass.states.get(SOLAR)

    assert state is not None
    # 4 kWh at 0.30 is 1.20 a day without the system, and 0.45 is paid with it.
    yearly = 365 * 0.75
    assert state.attributes["saving_last_365_days"] == pytest.approx(yearly, abs=0.5)
    years = 5000 / yearly
    expected = date(2024, 11, 14) + timedelta(days=round(years * 365))
    assert abs((date.fromisoformat(state.state) - expected).days) <= 15
    assert state.attributes["forecast"] is True
    assert state.attributes["saved_so_far_estimate"] == pytest.approx(2 * yearly, abs=1)
    assert state.attributes["paid_back_percent"] == pytest.approx(11, abs=0.1)
    assert hass.states.get(BATTERY) is None


async def test_the_battery_is_credited_with_its_own_part(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, use_store: Callable[..., Path]
) -> None:
    await _home(hass, freezer, 365, **INSTALLED, **BATTERY_SET)

    solar, battery = hass.states.get(SOLAR), hass.states.get(BATTERY)

    assert solar is not None and battery is not None
    # The battery moves 1 kWh a day from 0.30 to 0.15.
    assert battery.attributes["saving_last_365_days"] == pytest.approx(365 * 0.15, abs=0.5)
    assert solar.attributes["saving_last_365_days"] == pytest.approx(365 * 0.60, abs=0.5)


async def test_the_year_is_priced_once_a_day(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, use_store: Callable[..., Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    priced: list[date] = []
    real = payback_sensor.year_saving

    def counted(history: Any, data: Any, options: Any, span: Any) -> Any:
        priced.append(span.through)
        return real(history, data, options, span)

    monkeypatch.setattr(payback_sensor, "year_saving", counted)
    entry = await _home(hass, freezer, 365, **INSTALLED)
    freezer.move_to("2026-11-14 12:01:00+00:00")
    coordinator_of(entry).async_update_listeners()
    await hass.async_block_till_done(wait_background_tasks=True)
    assert priced == [date(2026, 11, 13)]

    freezer.move_to("2026-11-15 12:00:00+00:00")
    coordinator_of(entry).async_update_listeners()
    await hass.async_block_till_done(wait_background_tasks=True)
    # The nightly read of the plan comes with the new day, and new prices are worked out again.
    assert priced[1:] in ([date(2026, 11, 14)], [date(2026, 11, 14)] * 2)


@pytest.mark.parametrize(
    ("days", "installed"), [(200, "2024-11-14"), (365, "2026-06-01")],
    ids=["too little is recorded", "installed inside the year"],
)
async def test_no_day_before_a_year_is_recorded_with_it(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, use_store: Callable[..., Path],
    days: int, installed: str,
) -> None:
    await _home(hass, freezer, days, solar_cost=5000.0, solar_installed_on=installed)

    state = hass.states.get(SOLAR)

    assert state is not None
    assert state.state == "unknown"
    assert state.attributes["days_recorded"] < state.attributes["days_needed"]
    assert "saving_last_365_days" not in state.attributes


async def test_the_cost_is_set_and_cleared_on_its_own_page(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, use_store: Callable[..., Path]
) -> None:
    entry = await _home(hass, freezer, 1)
    assert hass.states.get(SOLAR) is None

    await configure(hass, entry.entry_id, payback=INSTALLED)
    await hass.async_block_till_done()
    assert options_of(entry)["solar_cost"] == 5000.0
    assert hass.states.get(SOLAR) is not None

    await configure(hass, entry.entry_id, payback={})
    await hass.async_block_till_done()
    assert "solar_cost" not in options_of(entry)
    assert hass.states.get(SOLAR) is None


async def test_a_cost_with_no_day_is_refused(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, use_store: Callable[..., Path]
) -> None:
    entry = await _home(hass, freezer, 1)
    menu = await open_menu(hass, entry.entry_id)

    flow = hass.config_entries.options
    await flow.async_configure(menu["flow_id"], {"next_step_id": "payback"})
    page = await flow.async_configure(menu["flow_id"], {"battery_cost": 900})

    assert page["step_id"] == "payback"
    assert page["errors"] == {"base": "cost_and_day"}
    hass.config_entries.options.async_abort(menu["flow_id"])
