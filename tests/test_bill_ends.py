"""Bills whose dates move: a last day given by the household, and a bill every so many days."""

from __future__ import annotations

from collections.abc import Callable
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from pytest_homeassistant_custom_component.common import MockConfigEntry
from utility_tariffs_lib.tariff import SlotEnergy

from custom_components.utility_tariffs.bill_ends import asks_for
from custom_components.utility_tariffs.board import BillBook, board_of
from custom_components.utility_tariffs.const import CONF_IMPORT_ENERGY, DOMAIN
from tests.options_support import open_menu
from tests.support.fuel import NOON, coordinator_of, options_of, setup_fuel
from tests.support.history import DUBLIN
from tests.support.meters import METER, set_meter

BILL = "sensor.electricity_tariff_bill_so_far"
LAST = "sensor.electricity_tariff_last_bill"


async def _home(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, first: date, **options: Any
) -> tuple[MockConfigEntry, Any]:
    """An import meter with half a kWh in every half hour from *first*, on 14 November at noon."""
    freezer.move_to(NOON)
    set_meter(hass, METER, 100.0)
    entry = await setup_fuel(hass, options={CONF_IMPORT_ENERGY: METER, **options})
    coordinator = coordinator_of(entry)
    cursor = datetime(first.year, first.month, first.day, tzinfo=DUBLIN).astimezone(timezone.utc)
    while cursor < datetime(2026, 11, 14, tzinfo=timezone.utc):
        end = cursor + timedelta(minutes=30)
        coordinator.accountant.store.record(SlotEnergy({"import": 0.5}), cursor, end)
        cursor = end
    coordinator.async_update_listeners()
    await hass.async_block_till_done()
    return entry, coordinator


async def _call(hass: HomeAssistant, entry: MockConfigEntry, name: str, **fields: Any) -> Any:
    reply = await hass.services.async_call(
        DOMAIN, name, {"config_entry_id": entry.entry_id, **fields},
        blocking=True, return_response=name == "set_bill_end",
    )
    await hass.async_block_till_done()
    return reply


async def _spans(hass: HomeAssistant, coordinator: Any) -> list[tuple[str, str, bool]]:
    board = await board_of(hass, coordinator, coordinator.held("bill_book", BillBook))
    return [(bill["start"], bill["end"], bill["confirmed"]) for bill in board["bills"]]


async def test_a_first_last_day_moves_the_bills_with_no_reload(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, use_store: Callable[..., Path]
) -> None:
    entry, coordinator = await _home(hass, freezer, date(2026, 8, 1))
    assert await _spans(hass, coordinator) == [
        ("2026-08-01", "2026-08-31", False), ("2026-09-01", "2026-09-30", False),
        ("2026-10-01", "2026-10-31", False),
    ]
    before = float(hass.states.get(BILL).state)

    reply = await _call(hass, entry, "set_bill_end", last_day="2026-11-04", replaces="2026-10-31")

    assert (reply["start"], reply["end"], reply["days"]) == ("2026-10-05", "2026-11-04", 31)
    # No day was chosen, so the one bill read says which day is usual.
    last = hass.states.get(LAST)
    assert (last.attributes["period_end"], last.attributes["dates_confirmed"]) == (
        "2026-11-04", True
    )
    assert float(last.state) == reply["total"]
    assert hass.states.get(BILL).attributes["period_start"] == "2026-11-05"
    assert float(hass.states.get(BILL).state) < before
    assert coordinator_of(entry) is coordinator  # with no reload


async def test_the_chosen_day_stays_usual_when_one_bill_is_late(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, use_store: Callable[..., Path]
) -> None:
    entry, coordinator = await _home(hass, freezer, date(2026, 6, 1), bill_start_day=1)

    await _call(hass, entry, "set_bill_end", last_day="2026-10-04", replaces="2026-09-30")

    assert await _spans(hass, coordinator) == [
        ("2026-06-01", "2026-06-30", False), ("2026-07-01", "2026-07-31", False),
        ("2026-08-01", "2026-08-31", False), ("2026-09-01", "2026-10-04", True),
        ("2026-10-05", "2026-10-31", False),
    ]
    assert hass.states.get(BILL).attributes["next_period_start"] == "2026-12-01"


async def test_a_total_is_compared_with_the_meters_and_kept(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, use_store: Callable[..., Path]
) -> None:
    entry, coordinator = await _home(hass, freezer, date(2026, 10, 1), bill_start_day=1)
    metered = float(hass.states.get(LAST).state)

    reply = await _call(
        hass, entry, "set_bill_end", last_day="2026-10-31", amount=round(metered + 10, 2)
    )

    assert reply["billed"] == pytest.approx(metered + 10)
    assert reply["difference"] == pytest.approx(10, abs=0.01)
    assert reply["difference_percent"] == pytest.approx(1000 / metered, abs=0.1)
    [bill] = (await board_of(hass, coordinator, BillBook()))["bills"]
    assert (bill["confirmed"], bill["billed"]) == (True, reply["billed"])
    assert bill["difference"] == reply["difference"]


async def test_a_saved_day_is_corrected_and_then_forgotten(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, use_store: Callable[..., Path]
) -> None:
    entry, coordinator = await _home(hass, freezer, date(2026, 9, 1), bill_start_day=1)
    estimated = await _spans(hass, coordinator)

    await _call(hass, entry, "set_bill_end", last_day="2026-11-02")
    await _call(hass, entry, "set_bill_end", last_day="2026-11-04")  # the same bill, put right
    assert options_of(entry)["bill_ends"] == [{"last_day": "2026-11-04", "amount": None}]

    await _call(hass, entry, "remove_bill_end", last_day="2026-11-04")
    assert "bill_ends" not in options_of(entry)
    assert await _spans(hass, coordinator) == estimated
    with pytest.raises(ServiceValidationError, match="No bill is saved"):
        await _call(hass, entry, "remove_bill_end", last_day="2026-11-04")


@pytest.mark.parametrize(
    ("last_day", "reason"),
    [
        ("2026-11-15", "not come yet"),
        ("2026-08-20", "another bill"),  # before the bill began
        ("2026-10-28", "another bill"),  # inside the one after it
        ("2026-11-10", "another bill"),  # past the next saved last day
    ],
)
async def test_a_day_that_is_not_in_the_bill_is_refused_and_nothing_is_saved(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, use_store: Callable[..., Path],
    last_day: str, reason: str,
) -> None:
    entry, _coordinator = await _home(hass, freezer, date(2026, 8, 1), bill_start_day=1)
    for day in ("2026-08-31", "2026-11-02"):
        await _call(hass, entry, "set_bill_end", last_day=day)
    held = options_of(entry)["bill_ends"]

    with pytest.raises(ServiceValidationError, match=reason):
        await _call(hass, entry, "set_bill_end", last_day=last_day, replaces="2026-09-30")

    assert options_of(entry)["bill_ends"] == held


async def test_a_bill_every_28_days_is_counted_from_one_of_them(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, use_store: Callable[..., Path]
) -> None:
    entry, coordinator = await _home(
        hass, freezer, date(2026, 9, 11), bill_days=28, bill_from="2026-10-09"
    )

    assert await _spans(hass, coordinator) == [
        ("2026-09-11", "2026-10-08", False), ("2026-10-09", "2026-11-05", False)
    ]
    now = hass.states.get(BILL).attributes
    assert (now["period_start"], now["next_period_start"]) == ("2026-11-06", "2026-12-04")

    await coordinator.ranker.async_refresh(date(2026, 11, 14))
    found = (await board_of(hass, coordinator, BillBook()))["comparison"]
    assert (found["year"], found["longest"]) == (13, 2)

    await _call(hass, entry, "set_bill_end", last_day="2026-11-07")  # read two days late
    now = hass.states.get(BILL).attributes
    assert (now["period_start"], now["next_period_start"]) == ("2026-11-08", "2026-12-06")


async def test_a_call_needs_a_meter(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, use_store: Callable[..., Path]
) -> None:
    freezer.move_to(NOON)
    entry = await setup_fuel(hass)

    with pytest.raises(ServiceValidationError, match="import meter"):
        await _call(hass, entry, "set_bill_end", last_day="2026-11-04")


def test_only_someone_who_gave_a_last_day_before_is_asked_for_the_next() -> None:
    ends = [date(2026, 8, 31), date(2026, 9, 30), date(2026, 10, 31)]

    def saved(*days: str) -> dict[str, Any]:
        return {"bill_ends": [{"last_day": day, "amount": None} for day in days]}

    assert asks_for({}, ends) is None
    assert asks_for(saved("2026-09-30"), ends) == ends[-1]
    assert asks_for(saved("2026-08-31"), ends) == ends[-1]
    assert asks_for(saved("2026-07-31"), ends) is None  # two bills went by with no answer
    assert asks_for(saved("2026-09-30", "2026-10-31"), ends) is None
    assert asks_for(saved("2026-09-30"), []) is None


async def test_the_dashboard_previews_saves_and_removes(
    hass: HomeAssistant, hass_ws_client: Callable[..., Any], freezer: FrozenDateTimeFactory,
    use_store: Callable[..., Path],
) -> None:
    client = await hass_ws_client(hass)  # before time is frozen
    entry, coordinator = await _home(hass, freezer, date(2026, 10, 1), bill_start_day=1)
    key = coordinator.fuel.key
    asked = {"key": key, "last_day": "2026-11-04", "replaces": "2026-10-31", "amount": 100}

    async def ask(number: int, what: str, **message: Any) -> dict[str, Any]:
        await client.send_json({"id": number, "type": f"{DOMAIN}/bill_end_{what}", **message})
        reply = await client.receive_json()
        await hass.async_block_till_done()
        return dict(reply)

    seen = await ask(1, "preview", **asked)
    assert (seen["result"]["end"], seen["result"]["billed"]) == ("2026-11-04", 100)
    assert "bill_ends" not in options_of(entry)

    done = await ask(2, "save", **asked)
    assert done["result"] == seen["result"]
    board = await board_of(hass, coordinator, BillBook())
    assert board["bills"][-1]["total"] == done["result"]["total"]
    assert board["dates"] == {
        "start": "2026-11-05", "end": "2026-11-30", "confirmed": False,
        "today": "2026-11-14", "ask": None,
    }

    refused = await ask(3, "preview", **{**asked, "last_day": "2026-12-24"})
    assert refused["error"]["code"] == "bill_end_future"
    assert (await ask(4, "remove", key=key, last_day="2026-11-04"))["success"]
    assert "bill_ends" not in options_of(entry)
    lost = await ask(5, "remove", key="nothing", last_day="2026-11-04")
    assert lost["error"]["code"] == "not_found"


async def test_only_an_administrator_changes_the_dates(
    hass: HomeAssistant, hass_ws_client: Callable[..., Any], hass_read_only_access_token: str,
    freezer: FrozenDateTimeFactory, use_store: Callable[..., Path],
) -> None:
    client = await hass_ws_client(hass, hass_read_only_access_token)
    entry, coordinator = await _home(hass, freezer, date(2026, 10, 1))

    await client.send_json({
        "id": 1, "type": f"{DOMAIN}/bill_end_remove", "key": coordinator.fuel.key,
        "last_day": "2026-10-31",
    })

    assert (await client.receive_json())["error"]["code"] == "unauthorized"


async def test_bills_counted_in_days_are_set_in_configure(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, use_store: Callable[..., Path]
) -> None:
    freezer.move_to(NOON)
    entry = await setup_fuel(hass)
    flow = hass.config_entries.options
    menu = await open_menu(hass, entry.entry_id)
    menu = await flow.async_configure(menu["flow_id"], {"next_step_id": "tariff_electricity"})
    page = await flow.async_configure(menu["flow_id"], {"next_step_id": "bills"})

    page = await flow.async_configure(page["flow_id"], {"bill_days": 28})
    assert page["errors"] == {"bill_from": "bill_from_needed"}
    [typed] = [key for key in page["data_schema"].schema if key == "bill_days"]
    assert typed.description["suggested_value"] == 28

    menu = await flow.async_configure(
        page["flow_id"], {"bill_days": 28, "bill_from": "2026-10-09"}
    )
    assert menu["step_id"] == "tariff"  # saved, and back where Bills was opened from
    menu = await flow.async_configure(menu["flow_id"], {"next_step_id": "init"})
    await hass.async_block_till_done()
    assert options_of(entry) == {"bill_days": 28, "bill_from": "2026-10-09"}
    assert menu["description_placeholders"]["electricity_summary"].endswith(
        "a bill every 28 days from 2026-10-09"
    )
