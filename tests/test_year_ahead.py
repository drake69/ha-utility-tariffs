"""The year ahead, and whether a fixed monthly payment covers it."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.typing import WebSocketGenerator
from utility_tariffs_lib.tariff import MissingLoad, MissingSeries, Revision, SlotEnergy

from custom_components.utility_tariffs import year_ahead as year_module
from custom_components.utility_tariffs.const import CONF_IMPORT_ENERGY, CONF_PAYMENT
from custom_components.utility_tariffs.payment import (
    GivenPayment,
    PaymentRefused,
    plan_on,
    with_payment,
)
from custom_components.utility_tariffs.year_ahead import DAYS_AHEAD, year_of
from tests.support.fuel import DATA, NOON, coordinator_of, options_of, setup_fuel
from tests.support.history import DUBLIN
from tests.support.meters import METER, set_meter

FLAT = {**DATA, "tariff": "flat", "area": "all"}
TODAY = date(2026, 11, 14)
BALANCE = "sensor.electricity_tariff_payment_account_balance"
SUGGESTED = "sensor.electricity_tariff_suggested_monthly_payment"
YEAR = "sensor.electricity_tariff_year_forecast"


@pytest.fixture
async def client(hass: HomeAssistant, hass_ws_client: WebSocketGenerator) -> Any:
    """Signed in before the clock is moved, as the token would be too old or too new after it."""
    assert await async_setup_component(hass, "http", {})
    return await hass_ws_client(hass)


async def _home(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, days: int,
    data: dict[str, str] = FLAT, **options: Any,
) -> MockConfigEntry:
    """A home that bought 0.5 kWh in every half hour of the last *days* days."""
    freezer.move_to(NOON)
    set_meter(hass, METER, 100.0)
    entry = await setup_fuel(
        hass, data, options={CONF_IMPORT_ENERGY: METER, "bill_start_day": 1, **options}
    )
    first = TODAY - timedelta(days=days)
    cursor = datetime(first.year, first.month, first.day, tzinfo=DUBLIN).astimezone(timezone.utc)
    history = coordinator_of(entry).accountant.store.history
    while cursor < datetime(2026, 11, 14, tzinfo=timezone.utc):
        end = cursor + timedelta(minutes=30)
        history.record(SlotEnergy({"import": 0.5}), cursor, end)
        cursor = end
    return entry


async def _ask(client: Any, kind: str, entry: MockConfigEntry, **fields: Any) -> dict[str, Any]:
    key = coordinator_of(entry).fuel.key
    await client.send_json_auto_id({"type": f"utility_tariffs/{kind}", "key": key, **fields})
    reply: dict[str, Any] = await client.receive_json()
    return reply


def _cost_of(entry: MockConfigEntry, days: int) -> float:
    """What *days* whole days at 24 kWh cost, from the plan's own price and standing charge."""
    data = coordinator_of(entry).data
    price = data.slot_at(datetime(2026, 11, 14, 12, tzinfo=timezone.utc)).import_price
    return float(24 * price * days)


async def test_the_year_is_forecast_from_last_year_and_needs_no_setting(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, use_store: Callable[..., Path],
    client: Any,
) -> None:
    entry = await _home(hass, freezer, 395)

    found = (await _ask(client, "year", entry))["result"]

    assert (found["payment"], found["account"], found["reason"]) == (None, None, None)
    forecast = found["forecast"]
    assert forecast["method"] == "last_year"
    assert forecast["change_percent"] == 0
    assert forecast["repeats_prices"] is False
    assert (forecast["from"], forecast["to"]) == ("2026-11-14", "2027-11-13")
    energy = _cost_of(entry, DAYS_AHEAD)
    assert forecast["likely"] >= energy  # the standing charge is on top
    assert forecast["high"] - forecast["likely"] == pytest.approx(energy * 0.2, rel=0.001)
    assert forecast["likely"] - forecast["low"] == pytest.approx(energy * 0.2, rel=0.001)


async def test_an_install_that_sets_no_payment_gains_nothing(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, use_store: Callable[..., Path],
) -> None:
    entry = await _home(hass, freezer, 60)

    assert CONF_PAYMENT not in options_of(entry)
    assert hass.states.get(BALANCE) is None and hass.states.get(SUGGESTED) is None
    row = er.async_get(hass).async_get(YEAR)
    assert row is not None and row.disabled_by is er.RegistryEntryDisabler.INTEGRATION
    assert year_of(coordinator_of(entry)).found is None  # nothing was worked out


async def test_the_forecast_sensor_shows_once_it_is_turned_on(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, use_store: Callable[..., Path],
) -> None:
    entry = await _home(hass, freezer, 395)
    er.async_get(hass).async_update_entity(YEAR, disabled_by=None)
    await coordinator_of(entry).accountant.store.async_save()
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)

    shown = hass.states.get(YEAR)
    assert shown is not None
    assert float(shown.state) >= _cost_of(entry, DAYS_AHEAD)
    assert shown.attributes["low"] < float(shown.state) < shown.attributes["high"]
    assert (shown.attributes["method"], shown.attributes["change_percent"]) == ("last_year", 0)
    assert shown.attributes["repeats_prices"] is False


async def test_a_new_home_says_what_is_missing(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, use_store: Callable[..., Path],
    client: Any,
) -> None:
    entry = await _home(hass, freezer, 3)

    found = (await _ask(client, "year", entry))["result"]

    assert (found["reason"], found["forecast"]) == ("days", None)


async def test_a_home_without_last_year_says_so(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, use_store: Callable[..., Path],
    client: Any,
) -> None:
    entry = await _home(hass, freezer, 40)

    found = (await _ask(client, "year", entry))["result"]

    assert found["forecast"]["method"] == "recent_days"
    assert found["forecast"]["change_percent"] is None


@pytest.mark.parametrize(("error", "reason"), [(MissingLoad, "load"), (MissingSeries, "prices")])
async def test_a_plan_that_cannot_be_priced_says_why(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, use_store: Callable[..., Path],
    client: Any, monkeypatch: pytest.MonkeyPatch,
    error: type[Exception], reason: str,
) -> None:
    def refused(*_args: Any) -> None:
        raise error("no")

    entry = await _home(hass, freezer, 40)
    monkeypatch.setattr(year_module, "cost_ahead", refused)

    found = (await _ask(client, "year", entry))["result"]

    assert (found["reason"], found["forecast"]) == (reason, None)


async def test_a_payment_is_saved_checked_and_shown_without_a_reload(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, use_store: Callable[..., Path],
    client: Any,
) -> None:
    entry = await _home(hass, freezer, 395)
    coordinator = coordinator_of(entry)

    reply = await _ask(
        client, "payment_save", entry, amount=50, pay_day=5, settles="2027-05-31", balance=-20.5
    )
    await hass.async_block_till_done(wait_background_tasks=True)

    found = reply["result"]
    assert found["payment"] == {
        "amount": 50.0, "pay_day": 5, "settles": "2027-05-31",
        "opened": "2026-11-01", "opening": -20.5,
    }
    account = found["account"]
    assert account["paid"] == 50.0  # the one on 5 November
    assert account["recorded"] == 1.0
    assert account["balance"] == pytest.approx(-20.5 + 50 - account["spent"], abs=0.01)
    assert account["verdict"] == "short"
    # Six more payments of what is suggested bring the account to nothing.
    then = account["at_settlement"]["likely"]
    assert then + 6 * (account["suggested"] - 50) == pytest.approx(0, abs=0.07)
    assert coordinator_of(entry) is coordinator
    balance, suggested = hass.states.get(BALANCE), hass.states.get(SUGGESTED)
    assert balance is not None and suggested is not None
    assert float(balance.state) == account["balance"]
    assert balance.attributes["expected_at_settlement"] == then
    assert balance.attributes["settles_on"] == "2027-05-31"
    assert float(suggested.state) == account["suggested"]
    assert suggested.attributes["current_payment"] == 50.0
    assert suggested.attributes["verdict"] == "short"

    gone = await _ask(client, "payment_remove", entry)
    await hass.async_block_till_done(wait_background_tasks=True)

    assert gone["result"]["payment"] is None and gone["result"]["forecast"]
    assert CONF_PAYMENT not in options_of(entry)
    assert hass.states.get(BALANCE) is None and hass.states.get(SUGGESTED) is None


async def test_the_cost_so_far_is_the_bill_so_far(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, use_store: Callable[..., Path],
    client: Any,
) -> None:
    entry = await _home(hass, freezer, 60)

    reply = await _ask(
        client, "payment_save", entry, amount=50, pay_day=5,
        settles="2027-05-31",
    )

    coordinator_of(entry).async_update_listeners()
    await hass.async_block_till_done()
    bill = hass.states.get("sensor.electricity_tariff_bill_so_far")
    assert bill is not None
    days = [row["total"] for row in bill.attributes["days"] if row["date"] < "2026-11-14"]
    assert reply["result"]["account"]["spent"] == pytest.approx(sum(days), abs=0.02)


async def test_days_that_were_not_recorded_are_told(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, use_store: Callable[..., Path],
    client: Any,
) -> None:
    entry = await _home(hass, freezer, 9)

    reply = await _ask(
        client, "payment_save", entry, amount=50, pay_day=5,
        settles="2027-05-31",
    )

    assert reply["result"]["account"]["recorded"] == pytest.approx(9 / 13, abs=0.001)


async def test_a_day_out_of_reach_is_refused_and_nothing_is_saved(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, use_store: Callable[..., Path],
    client: Any,
) -> None:
    entry = await _home(hass, freezer, 9)

    for settles in ("2026-11-13", "2027-11-15"):
        reply = await _ask(
            client, "payment_save", entry, amount=50, pay_day=5, settles=settles
        )
        assert reply["error"]["code"] == "payment_settles"
    assert CONF_PAYMENT not in options_of(entry)


async def test_only_an_administrator_changes_the_payment(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, use_store: Callable[..., Path],
    hass_ws_client: WebSocketGenerator, hass_read_only_access_token: str,
) -> None:
    client = await hass_ws_client(hass, hass_read_only_access_token)
    entry = await _home(hass, freezer, 40)

    refused = await _ask(client, "payment_save", entry, amount=5, pay_day=5, settles="2027-05-31")

    assert refused["error"]["code"] == "unauthorized"
    assert (await _ask(client, "payment_remove", entry))["error"]["code"] == "unauthorized"
    assert (await _ask(client, "year", entry))["success"]


async def test_a_tariff_with_no_meter_has_no_year(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, use_store: Callable[..., Path],
    client: Any,
) -> None:
    freezer.move_to(NOON)
    entry = await setup_fuel(hass, FLAT)

    reply = await _ask(client, "year", entry)

    assert reply["error"]["code"] == "not_found"
    assert await year_of(coordinator_of(entry)).async_read() is None


async def test_the_year_is_worked_out_once_a_day(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, use_store: Callable[..., Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    entry = await _home(hass, freezer, 40)
    asked: list[date] = []
    real = year_module.year_ahead

    def counted(history: Any, data: Any, options: Any, today: date) -> Any:
        asked.append(today)
        return real(history, data, options, today)

    monkeypatch.setattr(year_module, "year_ahead", counted)
    keeper = year_of(coordinator_of(entry))
    for _ in range(2):
        keeper.async_ask()
        keeper.async_ask()
        await hass.async_block_till_done(wait_background_tasks=True)
    assert asked == [TODAY]

    freezer.move_to("2026-11-15 12:00:00+00:00")
    keeper.async_ask()
    await hass.async_block_till_done(wait_background_tasks=True)
    assert asked[-1] == TODAY + timedelta(days=1)


async def test_a_dated_price_and_a_price_to_come_both_count(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, use_store: Callable[..., Path],
) -> None:
    entry = await _home(hass, freezer, 60)
    data = coordinator_of(entry).data
    now = data.definition
    before, after = replace(now, name="before"), replace(now, name="after")
    dated = replace(
        data,
        history=(Revision(date(2026, 1, 1), before), Revision(date(2026, 11, 5), now)),
        revisions=(Revision(TODAY, now), Revision(date(2027, 1, 1), after)),
    )

    (priced,) = year_module._priced_from(
        dated, coordinator_of(entry).fuel.options, date(2026, 10, 10), TODAY
    )

    assert [(r.first_day, r.definition.name) for r in priced.revisions] == [
        (date(2026, 10, 1), "before"), (date(2026, 11, 5), now.name), (date(2027, 1, 1), "after"),
    ]


async def _given(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> tuple[Any, Callable[..., dict[str, Any]]]:
    entry = await _home(hass, freezer, 1)
    data = coordinator_of(entry).data

    def save(options: dict[str, Any], today: date, amount: str, **more: Any) -> dict[str, Any]:
        settles = more.pop("settles", date(2027, 5, 31))
        return with_payment(
            data, options, GivenPayment(Decimal(amount), 5, settles, **more), today
        )

    return coordinator_of(entry).fuel.options, save


async def test_a_changed_amount_keeps_the_one_before(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, use_store: Callable[..., Path],
) -> None:
    options, save = await _given(hass, freezer)
    first = save(dict(options), TODAY, "50", balance=Decimal(12))
    same = save(first, TODAY + timedelta(days=40), "50")
    changed = save(same, TODAY + timedelta(days=50), "60")
    again = save(changed, TODAY + timedelta(days=50), "65")

    assert same[CONF_PAYMENT] == first[CONF_PAYMENT]
    assert changed[CONF_PAYMENT]["opened"] == "2026-11-01"  # still counted from there
    assert again[CONF_PAYMENT]["amounts"] == [
        {"from": "2026-11-14", "amount": 50.0}, {"from": "2027-01-03", "amount": 65.0},
    ]
    fresh = save(again, date(2027, 2, 10), "65", balance=Decimal(-30))
    assert (fresh[CONF_PAYMENT]["opened"], fresh[CONF_PAYMENT]["opening"]) == ("2027-02-01", -30.0)


async def test_the_account_starts_again_after_it_is_settled(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, use_store: Callable[..., Path],
) -> None:
    options, save = await _given(hass, freezer)
    saved = save(dict(options), TODAY, "50", balance=Decimal(12))

    last = plan_on(saved, date(2027, 5, 31))
    after = plan_on(saved, date(2027, 6, 1))
    later = plan_on(saved, date(2028, 7, 1))

    assert last is not None and after is not None and later is not None
    assert (last.opened, last.opening) == (date(2026, 11, 1), Decimal("12.0"))
    assert (after.opened, after.settles) == (date(2027, 6, 1), date(2028, 5, 31))
    assert after.opening == 0
    assert (later.opened, later.settles) == (date(2028, 6, 1), date(2029, 5, 31))
    kept = save(saved, date(2027, 7, 1), "50", settles=date(2028, 4, 30))
    assert kept[CONF_PAYMENT]["opened"] == "2027-06-01"
    with pytest.raises(PaymentRefused):
        save(saved, TODAY, "50", settles=date(2026, 1, 1))
