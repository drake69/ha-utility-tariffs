"""What the bundled dashboard shows beyond the entities: whole bills, their days and the ranges."""

from __future__ import annotations

from collections.abc import Callable
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.core import HomeAssistant
from homeassistant.helpers import issue_registry as ir
from pytest_homeassistant_custom_component.common import MockConfigEntry
from utility_tariffs_lib.tariff import SlotEnergy
from utility_tariffs_lib.tariffstore import layout

from custom_components.utility_tariffs.board import BillBook, board_of, coordinator_for, home_of
from custom_components.utility_tariffs.const import (
    CONF_COMPARE_BILLS,
    CONF_EXPORT_ENERGY,
    CONF_HOUSE_ENERGY,
    CONF_IMPORT_ENERGY,
    DOMAIN,
)
from custom_components.utility_tariffs.tile import build_tiles
from tests.support.building import build_store
from tests.support.feed import FEED, Feed
from tests.support.fixtures import export, tariff
from tests.support.fuel import GAS, NOON, coordinator_of, options_of, setup_fuel
from tests.support.history import DUBLIN, fill_october
from tests.support.meters import HOUSE, METER, book_energy, book_import, set_meter

SELECT = "select.electricity_tariff_compare_plans_over"
EXPORT = "sensor.meter_out"
TODAY = date(2026, 11, 14)
METERS = {
    CONF_IMPORT_ENERGY: METER, CONF_EXPORT_ENERGY: EXPORT, CONF_HOUSE_ENERGY: HOUSE,
}


@pytest.fixture
def selling(use_store: Callable[..., Path]) -> None:
    """The store's plan, sold together with a price for energy sent to the grid."""
    folder = use_store()
    for path, doc in {"plan": tariff(export="p/out"), "out": export()}.items():
        (folder / "ie" / "p" / path).mkdir(exist_ok=True)
        (folder / "ie" / "p" / path / "1.json").write_text(layout.dumps_tariff(doc), "utf-8")
    build_store(folder)


async def _home(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, options: dict[str, str] | None = None
) -> tuple[MockConfigEntry, Any]:
    """An electricity tariff with its meters set, on 14 November at noon."""
    freezer.move_to(NOON)
    chosen = METERS if options is None else options
    for entity_id in chosen.values():
        set_meter(hass, entity_id, 100.0)
    entry = await setup_fuel(hass, options=chosen)
    return entry, coordinator_of(entry)


def _fill(coordinator: Any, first: date, last: date, **flows: float) -> None:
    """The same energy in every half hour from the first day to the last. `house` is a load."""
    house = flows.pop("house", None)
    loads = {} if house is None else {"house": house}
    cursor = datetime(first.year, first.month, first.day, tzinfo=DUBLIN).astimezone(timezone.utc)
    after = last + timedelta(days=1)
    stop = datetime(after.year, after.month, after.day, tzinfo=DUBLIN).astimezone(timezone.utc)
    while cursor < stop:
        end = cursor + timedelta(minutes=30)
        coordinator.accountant.store.record(SlotEnergy(flows=flows, loads=loads), cursor, end)
        cursor = end


async def test_a_whole_bill_is_held_line_by_line_with_what_it_would_have_been(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, selling: None
) -> None:
    entry, coordinator = await _home(hass, freezer)
    _fill(coordinator, date(2026, 10, 1), date(2026, 10, 31), **{"import": 0.25, "export": 0.1},
          house=0.4)

    board = await board_of(hass, coordinator, BillBook())

    [bill] = board["bills"]
    assert (bill["start"], bill["end"], bill["days"]) == ("2026-10-01", "2026-10-31", 31)
    assert bill["whole"] is True
    assert sum(line["paid"] for line in bill["lines"]) == pytest.approx(bill["total"], abs=0.01)
    by_kind = {line["kind"]: line for line in bill["lines"]}
    assert by_kind["per_day"]["days"] == 31
    assert by_kind["export_credit"]["paid"] == pytest.approx(-bill["sold"], abs=0.01)
    assert by_kind["export_credit"]["kwh"] == pytest.approx(149.0)  # 0.1 in 1490 half hours
    assert bill["kwh"] == pytest.approx(372.5)
    # Every kWh the home used bought instead: more than was paid even before selling is counted.
    assert bill["without"] > bill["total"] + bill["sold"]


async def test_the_days_of_an_earlier_bill_add_up_to_it(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, selling: None
) -> None:
    _entry, coordinator = await _home(hass, freezer)
    _fill(coordinator, date(2026, 10, 1), date(2026, 10, 31), **{"import": 0.25, "export": 0.1})
    book, home = BillBook(), home_of(coordinator)
    assert home is not None

    days = book.days_of(home, date(2026, 10, 31))

    assert [days[0]["date"], days[-1]["date"], len(days)] == ["2026-10-01", "2026-10-31", 31]
    [bill] = book.bills
    # This plan rounds each band to the cent, on a day as on a bill: half a cent a band a day.
    assert sum(day["total"] for day in days) == pytest.approx(bill["total"], abs=0.005 * 2 * 31)
    assert sum(day["sold"] for day in days) == pytest.approx(bill["sold"], abs=0.005 * 31)
    assert bill["sold"] > 0
    assert bill["without"] is None  # no home use was recorded, so it is not guessed
    assert book.days_of(home, date(2026, 10, 30)) == []  # no bill ends on that day


async def test_the_earlier_bills_are_priced_again_only_when_the_history_moves(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, use_store: Callable[..., Path]
) -> None:
    _entry, coordinator = await _home(hass, freezer, {CONF_IMPORT_ENERGY: METER})
    fill_october(coordinator)
    book, home = BillBook(), home_of(coordinator)
    assert home is not None
    book.read(home)
    first = book.bills
    book_import(coordinator.accountant, 1.0, 9)  # today, which no earlier bill holds

    book.read(home)
    assert book.bills is first

    book_import(coordinator.accountant, 1.0, 9, day=13)
    book.read(home)
    assert book.bills is not first


async def test_the_bill_so_far_has_its_days_and_what_it_is_heading_for_without_solar(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, selling: None
) -> None:
    _entry, coordinator = await _home(hass, freezer)
    _fill(coordinator, date(2026, 11, 1), date(2026, 11, 13), **{"import": 0.1, "export": 0.1},
          house=0.3)
    book_energy(coordinator.accountant, 14, 9, flows={"import": 0.2}, loads={"house": 0.6})
    coordinator.async_update_listeners()  # what is priced once is priced again
    await hass.async_block_till_done()

    this_bill = (await board_of(hass, coordinator, BillBook()))["this_bill"]

    assert [day["date"] for day in this_bill["days"]][-1] == "2026-11-14"
    assert len(this_bill["days"]) == 14
    days = this_bill["days"]  # each rounded to the cent, which the bill's own line is not
    assert this_bill["sold"] == pytest.approx(sum(d["sold"] for d in days), abs=0.005 * len(days))
    a_day = this_bill["days"][0]["sold"]
    assert this_bill["sold_heading"] == pytest.approx(this_bill["sold"] + 16 * a_day, abs=0.005 * 17)
    heading = float(hass.states.get("sensor.electricity_tariff_bill_so_far").state)
    assert this_bill["without_heading"] > heading


async def test_a_tariff_with_no_meter_has_an_empty_board(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, use_store: Callable[..., Path]
) -> None:
    _entry, coordinator = await _home(hass, freezer, {})

    board = await board_of(hass, coordinator, BillBook())

    assert board == {
        "key": coordinator.fuel.key, "comparison": None, "comparing": False, "bills": [], "dates": None,
        "this_bill": None,
        "budget": None, "unset": [], "drawn": [], "power_sensors": None,
    }


async def test_each_meter_not_chosen_yet_is_named_with_the_sensors_that_fit(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, use_store: Callable[..., Path]
) -> None:
    _entry, coordinator = await _home(hass, freezer, {CONF_IMPORT_ENERGY: METER})

    unset = (await board_of(hass, coordinator, BillBook()))["unset"]

    assert {row["meter"] for row in unset} == {
        "export", "house", "battery_discharge", "battery_charge"
    }


async def test_a_price_feed_with_a_meter_has_its_bills_and_what_today_cost(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, feed: Feed
) -> None:
    feed.publish(date(2026, 10, 1), date(2026, 11, 15))
    freezer.move_to(NOON)
    set_meter(hass, METER, 100.0)
    entry = await setup_fuel(hass, FEED, options={CONF_IMPORT_ENERGY: METER})
    coordinator = coordinator_of(entry)
    fill_october(coordinator)
    book_import(coordinator.accountant, 1.0, 9)
    await coordinator.async_read_bill_prices()  # those of October, as a backfill asks
    await hass.async_block_till_done()

    assert hass.states.get("sensor.electricity_tariff_import_price").state == "0.25"
    assert hass.states.get("sensor.electricity_tariff_bill_so_far").state == "7.25"
    [tile] = (await build_tiles(hass))["tiles"]
    assert tile["cost_today"] > 0
    board = await board_of(hass, coordinator, BillBook())
    assert (len(board["bills"]), board["this_bill"]["waiting"]) == (1, 0)


async def _ranked(coordinator: Any, first: date) -> None:
    _fill(coordinator, first, date(2026, 10, 31), **{"import": 0.5})
    await coordinator.ranker.async_refresh(TODAY)


async def test_plans_are_compared_over_each_range_held(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, use_store: Callable[..., Path]
) -> None:
    _entry, coordinator = await _home(hass, freezer, {CONF_IMPORT_ENERGY: METER})
    await _ranked(coordinator, date(2026, 7, 1))  # four whole bills

    found = (await board_of(hass, coordinator, BillBook()))["comparison"]

    assert [row["bills"] for row in found["ranges"]] == [1, 3, 4]
    assert (found["over"], found["longest"], found["months"]) == (4, 4, 1)
    one, three, four = found["ranges"]
    assert (one["first"], three["first"], four["first"]) == (
        "2026-10-01", "2026-08-01", "2026-07-01"
    )
    assert one["last"] == four["last"] == "2026-10-31"
    assert one["saving"] < three["saving"] < four["saving"]
    for plan in four["plans"]:  # the lines of every bill in the range, added up
        lines = four["lines"]["Your plan" if plan["yours"] else plan["name"]]
        assert sum(line["paid"] for line in lines) == pytest.approx(plan["bill"], abs=0.05)


async def test_a_gap_in_the_history_ends_the_range(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, use_store: Callable[..., Path]
) -> None:
    _entry, coordinator = await _home(hass, freezer, {CONF_IMPORT_ENERGY: METER})
    _fill(coordinator, date(2026, 6, 1), date(2026, 8, 31), **{"import": 0.5})  # September is lost
    fill_october(coordinator)

    await coordinator.ranker.async_refresh(TODAY)

    assert list(coordinator.ranker.rankings) == [1]


async def test_the_range_chosen_moves_the_suggestion_and_is_kept(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, use_store: Callable[..., Path]
) -> None:
    entry, coordinator = await _home(hass, freezer, {CONF_IMPORT_ENERGY: METER})
    await _ranked(coordinator, date(2026, 8, 1))
    assert hass.states.get(SELECT).state == "longest"
    issue = ir.async_get(hass).async_get_issue(DOMAIN, "cheaper_plan")
    assert issue.translation_placeholders["first"] == "2026-08-01"

    await hass.services.async_call(
        "select", "select_option", {"entity_id": SELECT, "option": "1"}, blocking=True
    )
    await hass.async_block_till_done()

    assert hass.states.get(SELECT).state == "1"
    assert options_of(entry)[CONF_COMPARE_BILLS] == "1"
    assert coordinator_of(entry) is coordinator  # changed live, with no reload
    issue = ir.async_get(hass).async_get_issue(DOMAIN, "cheaper_plan")
    assert issue.translation_placeholders["first"] == "2026-10-01"
    [tile] = (await build_tiles(hass))["tiles"]
    assert tile["cheaper"]["bills"] == 1
    assert (await board_of(hass, coordinator, BillBook()))["comparison"]["select"] == SELECT


async def test_a_range_longer_than_the_history_falls_back_to_the_longest_held(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, use_store: Callable[..., Path]
) -> None:
    options = {CONF_IMPORT_ENERGY: METER}
    freezer.move_to(NOON)
    set_meter(hass, METER, 100.0)
    entry = await setup_fuel(hass, options={**options, CONF_COMPARE_BILLS: "12"})
    coordinator = coordinator_of(entry)
    await _ranked(coordinator, date(2026, 8, 1))

    assert coordinator.ranker.compared_over == 3


async def test_no_range_is_asked_for_without_a_meter(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, use_store: Callable[..., Path]
) -> None:
    await _home(hass, freezer, {})

    assert hass.states.get(SELECT) is None


async def test_the_websocket_commands_answer_for_one_tariff(
    hass: HomeAssistant,
    hass_ws_client: Callable[..., Any],
    freezer: FrozenDateTimeFactory,
    use_store: Callable[..., Path],
) -> None:
    client = await hass_ws_client(hass)  # before time is frozen
    _entry, coordinator = await _home(hass, freezer, {CONF_IMPORT_ENERGY: METER})
    fill_october(coordinator)
    key = coordinator.fuel.key

    async def ask(number: int, **message: str) -> dict[str, Any]:
        await client.send_json({"id": number, **message})
        return await client.receive_json()

    board = await ask(1, type=f"{DOMAIN}/board", key=key)
    days = await ask(2, type=f"{DOMAIN}/board_days", key=key, end="2026-10-31")
    lost = await ask(3, type=f"{DOMAIN}/board", key="nothing")
    no_days = await ask(4, type=f"{DOMAIN}/board_days", key="nothing", end="2026-10-31")

    assert board["result"]["bills"][0]["end"] == "2026-10-31"
    assert len(days["result"]["days"]) == 31
    assert lost["error"]["code"] == no_days["error"]["code"] == "not_found"


async def test_a_tariff_is_found_by_the_key_its_tile_names(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, use_store: Callable[..., Path]
) -> None:
    entry, _coordinator = await _home(hass, freezer, {})
    await setup_fuel(hass, GAS)
    gas = coordinator_of(entry, "gas")

    assert coordinator_for(hass, gas.fuel.key) is gas
    assert coordinator_for(hass, "nothing") is None
