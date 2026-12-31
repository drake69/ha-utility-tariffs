"""Hours a supplier announced at another price, on the prices, the bill and the costs."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.components.recorder import get_instance
from homeassistant.components.recorder.statistics import statistics_during_period
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from pytest_homeassistant_custom_component.common import async_fire_time_changed
from pytest_homeassistant_custom_component.components.recorder.common import (
    async_wait_recording_done,
)
from utility_tariffs_lib.tariff import standing_charge_per_day
from utility_tariffs_lib.tariffstore import folder_reader

from custom_components.utility_tariffs.const import CONF_IMPORT_ENERGY, DOMAIN
from custom_components.utility_tariffs.cost_statistics import statistic_id
from custom_components.utility_tariffs.device_prices import DayPricer
from custom_components.utility_tariffs.price_windows import saved_windows
from custom_components.utility_tariffs.tile import tile_of
from tests.support.building import build_store
from tests.support.fixtures import flat, tariff, write_store
from tests.support.fuel import DATA, NOON, coordinator_of, options_of, setup_fuel, state_of
from tests.support.meters import METER, book_import, set_meter

ACTIVE = "binary_sensor.electricity_tariff_special_price_hours"
TODAY, YESTERDAY = "2026-11-14", "2026-11-13"
MIDNIGHT = datetime(2026, 11, 13, tzinfo=timezone.utc)  # Dublin is on UTC in November
NETWORK = tariff(name="Network", provider="Grid Co", component="network")  # 0.30, 0.15 at night
SUPPLY = tariff(
    name="Energy", provider="Supply Co", component="supply", bands=[{"name": "All day"}],
    areas={"all": {"standing": "0", "rates": {"All day": "0.1"}}},
)
PAIR = {**DATA, "provider": "grid", "tariff": "net",
        "supply_provider": "sup", "supply_tariff": "energy", "supply_area": "all"}
# The first 10 kWh of a month at 0.10 and the rest at 0.15, with fuel at 0.04 on every kWh.
TIERS = {"total": {"kind": "sum", "of": {
    "energy": {"kind": "tiered_energy", "limits": "month", "blocks": {
        "first": {"from_kwh": "0", "upto_kwh": "10", "price": "0.1"},
        "rest": {"from_kwh": "10", "price": "0.15"}}},
    "fuel": {"kind": "per_kwh", "amount": "0.04"},
    "standing": {"kind": "per_day"},
}}}


@pytest.fixture(autouse=True)
def _enable_custom_integrations(recorder_mock: object, enable_custom_integrations: None) -> None:
    """Start the recorder before `hass`."""


@pytest.fixture
def follow(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, use_store: Callable[..., Path],
    tmp_path: Path,
) -> Callable[..., Any]:
    """Follow a plan with an import meter, at noon on 14 November."""

    async def start(data: dict[str, Any] = DATA, files: dict[str, Any] | None = None) -> Any:
        if files:
            folder = write_store(tmp_path / "own", files)
            build_store(folder)
            use_store(folder_reader(folder))
        freezer.move_to(NOON)
        set_meter(hass, METER, 100.0)
        return await setup_fuel(hass, data, options={CONF_IMPORT_ENERGY: METER})

    return start


async def _call(hass: HomeAssistant, entry: Any, action: str, **fields: Any) -> Any:
    reply = await hass.services.async_call(
        DOMAIN, action, {"config_entry_id": entry.entry_id, **fields},
        blocking=True, return_response=action != "remove_price_window",
    )
    await hass.async_block_till_done(wait_background_tasks=True)
    return reply


async def _state(hass: HomeAssistant, entry: Any, first: str, last: str, **terms: Any) -> Any:
    """State an offer from *first* to *last* today."""
    return await _call(
        hass, entry, "set_price_window", start=f"{TODAY} {first}", end=f"{TODAY} {last}", **terms
    )


async def _at(hass: HomeAssistant, freezer: FrozenDateTimeFactory, clock: str) -> None:
    freezer.move_to(f"{TODAY} {clock}:00+00:00")
    async_fire_time_changed(hass)
    await hass.async_block_till_done()


async def test_free_hours_are_the_price_the_band_and_the_cheapest_time_while_they_last(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, use_store: Callable[..., Path],
    follow: Callable[..., Any],
) -> None:
    entry = await follow()
    assert hass.states.get(ACTIVE) is None  # nobody who has no offers is shown one

    reply = await _state(hass, entry, "14:00", "16:00")

    assert reply == {
        "start": "2026-11-14T14:00:00+00:00", "end": "2026-11-14T16:00:00+00:00",
        "name": "Free hours", "percent_off": 100.0, "price": None, "covers": "all",
    }
    waiting = hass.states.get(ACTIVE)
    assert waiting is not None and waiting.state == "off"
    assert waiting.attributes["current"] is None and waiting.attributes["next"] == reply
    assert state_of(hass, "cheapest_window_start") == "2026-11-14T14:00:00+00:00"
    rows = tile_of(hass, coordinator_of(entry))
    assert rows["offers"] == [reply]
    [free] = [row for row in rows["prices"] if row["band"] == "Free hours"]
    assert (free["price"], free["level"]) == (0.0, "low")
    assert {row["level"] for row in rows["prices"] if row["band"] == "Night"} == {"low"}

    await _at(hass, freezer, "14:30")
    assert hass.states.get(ACTIVE).state == "on"
    assert float(state_of(hass, "import_price")) == 0
    assert state_of(hass, "import_rate_band") == "Free hours"
    await _at(hass, freezer, "16:00")
    assert hass.states.get(ACTIVE).state == "off"
    assert float(state_of(hass, "import_price")) == 0.3


@pytest.mark.parametrize(("terms", "price", "name", "level"), [
    ({"percent_off": 50}, 0.15, "Special price", "low"),
    ({"price": 0.2}, 0.2, "Special price", "mid"),
    ({"price": 0.9, "name": "Peak event"}, 0.9, "Peak event", "high"),
    ({"covers": "energy"}, 0.0, "Free hours", "low"),  # this plan sells one all-in price
])
async def test_an_offer_changes_the_price_by_its_own_terms(
    hass: HomeAssistant, use_store: Callable[..., Path], follow: Callable[..., Any],
    terms: dict[str, Any], price: float, name: str, level: str,
) -> None:
    entry = await follow()
    await _state(hass, entry, "11:30", "13:00", **terms)

    assert float(state_of(hass, "import_price")) == price
    rows = tile_of(hass, coordinator_of(entry))["prices"]
    [row] = [row for row in rows if row["band"] == name]
    assert row["level"] == level


async def test_a_free_hour_already_gone_is_a_line_on_the_bill_until_it_is_removed(
    hass: HomeAssistant, use_store: Callable[..., Path], follow: Callable[..., Any],
) -> None:
    entry = await follow()
    book_import(coordinator_of(entry).accountant, 2.0, hour=10, day=13)
    await coordinator_of(entry).async_refresh()
    before = float(state_of(hass, "bill_so_far"))

    await _call(hass, entry, "set_price_window", start=f"{YESTERDAY} 10:00",
                end=f"{YESTERDAY} 11:00", name="Happy hours")

    assert float(state_of(hass, "bill_so_far")) == pytest.approx(before - 0.60)
    bill = hass.states.get("sensor.electricity_tariff_bill_so_far")
    assert bill is not None
    lines = {line["line"]: line["paid"] for line in bill.attributes["lines"]}
    assert lines["Happy hours"] == pytest.approx(-0.60)

    await _call(hass, entry, "remove_price_window", start=f"{YESTERDAY} 10:00")
    assert float(state_of(hass, "bill_so_far")) == pytest.approx(before)
    assert "price_windows" not in options_of(entry)


async def _cost_of_hours(hass: HomeAssistant, entry: Any) -> dict[int, float]:
    """What the energy of each hour of 13 November cost, without the standing charge."""
    await async_wait_recording_done(hass)
    coordinator = coordinator_of(entry)
    wanted = statistic_id(coordinator.fuel.store_key, "import")
    found = await get_instance(hass).async_add_executor_job(
        statistics_during_period, hass, MIDNIGHT, MIDNIGHT + timedelta(days=1), {wanted}, "hour",
        None, {"sum"},
    )
    totals = {datetime.fromtimestamp(r["start"], timezone.utc).hour: r["sum"] for r in found[wanted]}
    plans = [coordinator.data.definition]
    if coordinator.data.pair is not None:
        plans.append(coordinator.data.pair.definition)
    standing = float(sum(standing_charge_per_day(plan) for plan in plans)) / 24
    return {h: round(total - totals[h - 1] - standing, 3) for h, total in totals.items() if h}


@pytest.mark.parametrize(("terms", "cost"), [
    ({}, 0.0),
    ({"percent_off": 50}, 2 * 0.07 + 2 * 0.095),  # half of 0.14, then half of 0.19
    ({"covers": "energy"}, 4 * 0.04),  # the fuel charge stays
    ({"price": 0.05}, 0.20),
])
async def test_the_costs_of_a_stepped_price_follow_the_offer(
    hass: HomeAssistant, use_store: Callable[..., Path], follow: Callable[..., Any],
    terms: dict[str, Any], cost: float,
) -> None:
    entry = await follow({**DATA, "tariff": "flat", "area": "all"},
                         {"p/flat/1.json": flat("0.14", bill=TIERS)})
    coordinator = coordinator_of(entry)
    book_import(coordinator.accountant, 8.0, hour=9, day=13)
    book_import(coordinator.accountant, 4.0, hour=10, day=13)
    book_import(coordinator.accountant, 1.0, hour=12, day=13)

    await _call(hass, entry, "set_price_window", start=f"{YESTERDAY} 10:00",
                end=f"{YESTERDAY} 12:00", **terms)

    hours = await _cost_of_hours(hass, entry)
    assert hours[9] == pytest.approx(8 * 0.14, abs=0.002)
    assert hours[10] == pytest.approx(cost, abs=0.002)
    assert hours[12] == pytest.approx(0.19, abs=0.002)  # the energy of the offer still counts

    history = coordinator.accountant.store.history
    [day] = history.between(MIDNIGHT.date(), MIDNIGHT.date())
    paid = DayPricer(history, coordinator.data, coordinator.fuel.options, MIDNIGHT.date()).prices(day).paid
    assert paid[20] == pytest.approx(cost / 4, abs=0.001)
    assert paid[24] == pytest.approx(0.19)


@pytest.mark.parametrize(("terms", "network", "supply"), [
    ({}, 0.0, 0.0),
    ({"percent_off": 50}, 0.15, 0.05),
    ({"price": 0.25}, 0.0, 0.25),
    ({"covers": "energy"}, 0.3, 0.0),
])
async def test_a_home_on_two_plans_has_the_offer_from_its_supplier(
    hass: HomeAssistant, follow: Callable[..., Any],
    terms: dict[str, Any], network: float, supply: float,
) -> None:
    entry = await follow(PAIR, {"grid/net/1.json": NETWORK, "sup/energy/1.json": SUPPLY})
    coordinator = coordinator_of(entry)
    book_import(coordinator.accountant, 2.0, hour=10, day=13)
    await coordinator.async_refresh()
    before = float(state_of(hass, "bill_so_far"))
    await _state(hass, entry, "12:00", "13:00", name="Offer", **terms)

    assert float(state_of(hass, "network_import_price")) == pytest.approx(network)
    assert float(state_of(hass, "supplier_import_price")) == pytest.approx(supply)
    assert float(state_of(hass, "import_price")) == pytest.approx(network + supply)
    assert state_of(hass, "import_rate_band") == "Offer"
    bands = {slot.import_band for slot in coordinator.data.slots}
    assert bands == {"Day", "Night", "Offer"}  # the plans' own bands keep their names
    seen = hass.states.get("sensor.electricity_tariff_supplier_import_price")
    assert seen is not None and seen.attributes["cheapest"] is (supply <= 0.1)

    await _call(hass, entry, "set_price_window", start=f"{YESTERDAY} 10:00",
                end=f"{YESTERDAY} 11:00", name="Offer", **terms)
    saved = 2 * (0.4 - network - supply)
    assert float(state_of(hass, "bill_so_far")) == pytest.approx(before - saved, abs=0.011)
    hours = await _cost_of_hours(hass, entry)
    assert hours[10] == pytest.approx(2 * (network + supply), abs=0.002)


async def test_the_off_peak_price_is_the_plans_own_and_a_free_hour_counts_as_off_peak(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, use_store: Callable[..., Path],
    follow: Callable[..., Any],
) -> None:
    entry = await follow()
    off_peak = "binary_sensor.electricity_tariff_off_peak"
    await _state(hass, entry, "14:00", "15:00")
    await _state(hass, entry, "23:00", "23:30", price=0.5)

    seen = []
    for clock in ("13:30", "14:30", "15:00", "23:00", "23:30"):
        await _at(hass, freezer, clock)
        seen.append(hass.states.get(off_peak).state)
    assert seen == ["off", "on", "off", "off", "on"]


async def test_an_offer_stated_again_is_replaced_and_all_are_listed(
    hass: HomeAssistant, use_store: Callable[..., Path], follow: Callable[..., Any],
) -> None:
    entry = await follow()
    await _state(hass, entry, "18:00", "19:00", price=0.05)
    await _state(hass, entry, "14:00", "16:00")
    await _state(hass, entry, "14:00", "15:00", percent_off=25)

    found = await _call(hass, entry, "get_price_windows")

    assert found["currency"] == "EUR"
    assert [(w["start"][11:16], w["end"][11:16], w["percent_off"], w["price"])
            for w in found["windows"]] == [("14:00", "15:00", 25.0, None), ("18:00", "19:00", None, 0.05)]
    assert [w.price for w in saved_windows(options_of(entry))] == [None, Decimal("0.05")]


@pytest.mark.parametrize(("offer", "reason"), [
    ({"start": f"{TODAY} 16:00", "end": f"{TODAY} 14:00"}, "end_before_start"),
    ({"start": f"{TODAY} 13:10", "end": f"{TODAY} 14:00"}, "price_window_half_hours"),
    ({"start": f"{TODAY} 14:30", "end": f"{TODAY} 16:00"}, "price_window_overlap"),
    ({"start": f"{TODAY} 17:00", "end": f"{TODAY} 18:00", "name": "Night"}, "price_window_name"),
    ({"start": f"{TODAY} 17:00", "end": f"{TODAY} 18:00", "price": 0.1, "covers": "energy"},
     "price_window_energy_price"),
])
async def test_an_offer_that_makes_no_sense_is_refused_and_nothing_is_saved(
    hass: HomeAssistant, use_store: Callable[..., Path], follow: Callable[..., Any],
    offer: dict[str, Any], reason: str,
) -> None:
    entry = await follow()
    await _state(hass, entry, "14:00", "15:00")
    held = options_of(entry)

    with pytest.raises(ServiceValidationError) as refused:
        await _call(hass, entry, "set_price_window", **offer)

    assert refused.value.translation_key == reason
    assert options_of(entry) == held


async def test_removing_hours_never_stated_is_refused(
    hass: HomeAssistant, use_store: Callable[..., Path], follow: Callable[..., Any],
) -> None:
    entry = await follow()
    with pytest.raises(ServiceValidationError) as refused:
        await _call(hass, entry, "remove_price_window", start=f"{TODAY} 14:00")
    assert refused.value.translation_key == "price_window_not_saved"
