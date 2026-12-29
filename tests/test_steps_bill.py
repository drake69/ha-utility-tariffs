"""The figures for one day, and the forecast, of a tariff whose price steps with the units used."""

from __future__ import annotations

from collections.abc import Callable
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.core import HomeAssistant
from utility_tariffs_lib.tariff import SlotEnergy

from custom_components.utility_tariffs.board import BillBook, board_of, home_of
from custom_components.utility_tariffs.const import (
    CONF_HOUSE_ENERGY,
    CONF_IMPORT_ENERGY,
    CONF_MANUAL,
)
from custom_components.utility_tariffs.priced import daily_saving_now
from custom_components.utility_tariffs.tile import build_tiles
from tests.support.fuel import DATA, NOON, coordinator_of, setup_fuel
from tests.support.manual import BASE
from tests.support.meters import HOUSE, METER, set_meter

BILL = "sensor.electricity_tariff_bill_so_far"
# 0.30 for the first 10 kWh of a bill, then 0.10. Nothing else is charged.
STEPS = {
    **BASE, "timezone": "Europe/Dublin", "periods": [], "bill_start_day": 1,
    "standing_charge": 0.0, "levy": 0.0, "vat_rate": 0.0, "export_rate": 0.0,
    "tiers": [{"rate": 0.30, "upto": 10.0}, {"rate": 0.10}],
}


@pytest.fixture(name="home")
async def _home(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, use_store: Callable[..., Path]
) -> Any:
    """2 kWh bought and 3 used each day of October and up to 14 November at noon."""
    freezer.move_to(NOON)
    set_meter(hass, METER, 100.0)
    set_meter(hass, HOUSE, 100.0)
    options = {CONF_IMPORT_ENERGY: METER, CONF_HOUSE_ENERGY: HOUSE}
    entry = await setup_fuel(hass, {**DATA, CONF_MANUAL: STEPS}, options=options)
    coordinator = coordinator_of(entry)
    start = datetime(2026, 10, 1, 10, tzinfo=timezone.utc)
    while start <= datetime(2026, 11, 14, 10, tzinfo=timezone.utc):
        energy = SlotEnergy(flows={"import": 2.0}, loads={"house": 3.0})
        coordinator.accountant.store.record(energy, start, start + timedelta(minutes=30))
        start += timedelta(days=1)
    coordinator.async_update_listeners()
    await hass.async_block_till_done()
    return coordinator


async def test_the_days_add_up_to_the_bill(hass: HomeAssistant, home: Any) -> None:
    this_bill = (await board_of(hass, home, BillBook()))["this_bill"]
    totals = [day["total"] for day in this_bill["days"]]

    assert totals == pytest.approx([0.60] * 5 + [0.20] * 9)
    assert float(hass.states.get(BILL).state) == pytest.approx(sum(totals))


async def test_the_forecast_goes_through_the_steps_still_to_come(
    hass: HomeAssistant, home: Any
) -> None:
    bill = hass.states.get(BILL)

    assert bill.attributes["projected_bill"] == pytest.approx(8.0)  # 10 kWh at 0.30, 50 at 0.10
    [total] = [row for row in bill.attributes["rows"] if row["line"] == "Total"]
    assert total["projected"] == pytest.approx(8.0)


async def test_the_days_of_a_closed_bill_add_up_too(hass: HomeAssistant, home: Any) -> None:
    book = BillBook()
    [october] = (await board_of(hass, home, book))["bills"]
    days = book.days_of(home_of(home), date(2026, 10, 31))

    assert october["total"] == pytest.approx(3.0 + 5.2)
    assert sum(day["total"] for day in days) == pytest.approx(october["total"])


async def test_what_today_cost_is_at_the_step_today_reached(
    hass: HomeAssistant, home: Any
) -> None:
    [tile] = (await build_tiles(hass))["tiles"]

    assert tile["cost_today"] == pytest.approx(0.20)


async def test_a_day_of_saving_is_worked_out_at_the_steps_of_both_bills(
    hass: HomeAssistant, home: Any
) -> None:
    """Without the system the home reaches the lower price a day earlier."""
    days = daily_saving_now(home)

    assert days[0]["would_have_paid"] == pytest.approx(0.90)
    assert days[3]["would_have_paid"] == pytest.approx(0.50)  # one kWh at 0.30, two at 0.10
    assert days[-1]["saved"] == pytest.approx(0.10)
