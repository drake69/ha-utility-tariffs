"""The bill of a plan whose price follows a half-hourly feed, and the prices it waits for."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import Any

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.core import HomeAssistant
from homeassistant.helpers import issue_registry as ir
from pytest_homeassistant_custom_component.common import async_fire_time_changed
from utility_tariffs_lib.tariff import SlotEnergy

from custom_components.utility_tariffs.board import BillBook, board_of, home_of
from custom_components.utility_tariffs.const import (
    CONF_HOUSE_ENERGY,
    CONF_IMPORT_ENERGY,
    CONF_PAST_PLANS,
    CONF_SWITCH_DAY,
    DOMAIN,
)
from custom_components.utility_tariffs.tile import build_tiles
from tests.support.feed import FEED, Feed, day_prices
from tests.support.fuel import DATA, NOON, coordinator_of, setup_fuel, subentry_id
from tests.support.meters import HOUSE, METER, set_meter

BILL = "sensor.electricity_tariff_bill_so_far"
LAST_BILL = "sensor.electricity_tariff_last_bill"
SAVING = "sensor.electricity_tariff_savings_this_bill_period"
FLAT = {**DATA, "tariff": "flat", "area": "all", "name": "P Energy Flat"}
FULL_DAY = 0.5 * sum(float(p) for p in day_prices(date(2026, 11, 2)))


def _half_hours(coordinator: Any, first: datetime, stop: datetime) -> None:
    """0.5 kWh bought and 1 used in every half hour."""
    while first < stop:
        end = first + timedelta(minutes=30)
        energy = SlotEnergy(flows={"import": 0.5}, loads={"house": 1.0})
        coordinator.accountant.store.record(energy, first, end)
        first = end


async def _home(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, data: dict[str, Any] = FEED
) -> Any:
    freezer.move_to(NOON)
    set_meter(hass, METER, 100.0)
    set_meter(hass, HOUSE, 100.0)
    options = {CONF_IMPORT_ENERGY: METER, CONF_HOUSE_ENERGY: HOUSE}
    return await setup_fuel(hass, data, options=options)


async def _used(hass: HomeAssistant, entry: Any, first: datetime, stop: datetime) -> Any:
    """Book the use, then read the prices of its days as a backfill does."""
    coordinator = coordinator_of(entry)
    _half_hours(coordinator, first, stop)
    await coordinator.async_read_bill_prices()
    await hass.async_block_till_done()
    return coordinator


def _utc(month: int, day: int, hour: int = 0) -> datetime:
    return datetime(2026, month, day, hour, tzinfo=timezone.utc)


async def test_the_bill_adds_each_half_hour_at_its_published_price(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, feed: Feed
) -> None:
    feed.publish(date(2026, 11, 1), date(2026, 11, 15))
    entry = await _home(hass, freezer)
    coordinator = await _used(hass, entry, _utc(11, 1), _utc(11, 3))

    bill = hass.states.get(BILL)
    standing = _standing(coordinator)

    assert float(bill.state) == pytest.approx(2 * FULL_DAY + standing, abs=0.01)
    assert bill.attributes["complete"] is True
    assert bill.attributes["half_hours_waiting"] == 0
    assert bill.attributes["projected_bill"] > float(bill.state)
    this_bill = (await board_of(hass, coordinator, BillBook()))["this_bill"]
    assert [day["date"] for day in this_bill["days"]] == ["2026-11-01", "2026-11-02"]
    assert float(hass.states.get(SAVING).state) == pytest.approx(2 * FULL_DAY, abs=0.01)


def _standing(coordinator: Any) -> float:
    """The daily charge of 1 to 14 November, as the plan's own bill lists it."""
    rows = {row["line"]: row["paid"] for row in _rows(coordinator)}
    return next(paid for line, paid in rows.items() if "tanding" in line)


def _rows(coordinator: Any) -> list[dict[str, Any]]:
    state = coordinator.hass.states.get(BILL)
    return list(state.attributes["rows"])


async def test_what_today_cost_is_shown_once_its_prices_are_in(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, feed: Feed
) -> None:
    feed.publish(date(2026, 11, 1), date(2026, 11, 15))
    entry = await _home(hass, freezer)
    await _used(hass, entry, _utc(11, 14), _utc(11, 14, 6))

    [tile] = (await build_tiles(hass))["tiles"]

    assert tile["cost_today"] >= 12 * 0.5 * 0.10


async def test_a_half_hour_with_no_price_is_counted_and_left_out(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, feed: Feed
) -> None:
    """12 November is not published. Its energy is in no total and the bill says how much waits."""
    feed.publish(date(2026, 11, 1), date(2026, 11, 11))
    feed.publish(date(2026, 11, 13), date(2026, 11, 15))
    entry = await _home(hass, freezer)
    coordinator = await _used(hass, entry, _utc(11, 11), _utc(11, 14))

    bill = hass.states.get(BILL)

    assert float(bill.state) == pytest.approx(2 * FULL_DAY + _standing(coordinator), abs=0.01)
    assert bill.attributes["complete"] is False
    assert bill.attributes["half_hours_waiting"] == 48
    this_bill = (await board_of(hass, coordinator, BillBook()))["this_bill"]
    assert this_bill["waiting"] == 48
    assert "2026-11-12" not in [day["date"] for day in this_bill["days"]]

    feed.publish(date(2026, 11, 12), date(2026, 11, 12))
    await coordinator.async_refresh()
    await hass.async_block_till_done()

    bill = hass.states.get(BILL)
    assert float(bill.state) == pytest.approx(3 * FULL_DAY + _standing(coordinator), abs=0.01)
    assert bill.attributes["half_hours_waiting"] == 0


async def test_a_bill_that_waits_for_more_than_a_day_of_prices_is_unknown(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, feed: Feed
) -> None:
    feed.publish(date(2026, 11, 1), date(2026, 11, 10))
    feed.publish(date(2026, 11, 14), date(2026, 11, 15))
    entry = await _home(hass, freezer)
    await _used(hass, entry, _utc(11, 10), _utc(11, 14))

    assert hass.states.get(BILL).state == "unknown"


async def test_a_closed_bill_reads_prices_older_than_the_month_the_first_read_holds(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, feed: Feed
) -> None:
    feed.publish(date(2026, 10, 1), date(2026, 11, 15))
    entry = await _home(hass, freezer)
    coordinator = await _used(hass, entry, _utc(9, 30, 23), _utc(11, 1))

    last = hass.states.get(LAST_BILL)
    october = 0.5 * sum(
        float(price) for day in range(1, 32) for price in day_prices(date(2026, 10, day))
    )

    book = BillBook()
    [bill] = (await board_of(hass, coordinator, book))["bills"]
    assert float(last.state) == pytest.approx(bill["total"], abs=0.01)
    assert float(last.state) > october
    assert bill["waiting"] == 0
    assert len(book.days_of(home_of(coordinator), date(2026, 10, 31))) == 31


async def test_the_days_on_a_feed_plan_followed_before_keep_its_prices(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, feed: Feed
) -> None:
    """On the feed until 8 November, on a flat price since."""
    feed.publish(date(2026, 11, 1), date(2026, 11, 15))
    data = {**FLAT, CONF_PAST_PLANS: [{**FEED, CONF_SWITCH_DAY: "2026-11-08"}]}
    entry = await _home(hass, freezer, data)
    coordinator = await _used(hass, entry, _utc(11, 7), _utc(11, 9))

    days = (await board_of(hass, coordinator, BillBook()))["this_bill"]["days"]

    assert [day["date"] for day in days] == ["2026-11-07", "2026-11-08"]
    assert days[0]["total"] >= FULL_DAY
    assert days[0]["total"] - FULL_DAY < 1.5  # the daily charge
    assert days[0]["total"] != pytest.approx(days[1]["total"], abs=0.01)


async def test_a_price_over_an_hour_late_opens_a_repair_that_clears_when_it_arrives(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, feed: Feed
) -> None:
    feed.publish(date(2026, 11, 1), date(2026, 11, 14))
    entry = await _home(hass, freezer)
    issue = f"prices_waiting_{subentry_id(entry)}"
    issues = ir.async_get(hass)
    assert issues.async_get_issue(DOMAIN, issue) is None

    async def at(when: datetime) -> None:
        freezer.move_to(when)
        async_fire_time_changed(hass, when)
        await hass.async_block_till_done(wait_background_tasks=True)

    await at(_utc(11, 15, 0) + timedelta(minutes=30))
    assert issues.async_get_issue(DOMAIN, issue) is None  # half an hour late
    await at(_utc(11, 15, 1) + timedelta(minutes=30))
    assert issues.async_get_issue(DOMAIN, issue) is not None

    feed.publish(date(2026, 11, 15), date(2026, 11, 15))
    await at(_utc(11, 15, 1) + timedelta(minutes=32))  # read again with no one asking
    assert issues.async_get_issue(DOMAIN, issue) is None
    # Two reads asked for at once leave a debounce timer that unloading does not know of, so it is
    # run out, with nothing loaded to start another.
    assert await hass.config_entries.async_unload(entry.entry_id)
    await at(_utc(11, 15, 1) + timedelta(minutes=33))
