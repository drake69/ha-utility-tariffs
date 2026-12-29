"""Price steps of a utility of your own: a price that changes with the units used in a bill."""

from __future__ import annotations

from typing import Any

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.config_entries import SOURCE_RECONFIGURE, SOURCE_USER
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError

from custom_components.utility_tariffs.const import DOMAIN
from custom_components.utility_tariffs.manual import steps_of, tiers_from, with_changes
from tests.support.fuel import NOON
from tests.support.meters import pass_minute, set_meter
from tests.support.utility import NIGHT, RATES, add_first

METER = "sensor.tank_used"
TYPICAL = {"typical_amount": 60.0, "typical_per": "month"}  # the test clock is 14 November 2026
FORM = {k: v for k, v in RATES.items() if k != "bill_start_day"}
SECOND = {"after": 8.0, "rate": 0.8}  # the base price of 1.0 covers the first 8 units
THIRD = {"after": 15.0, "rate": 0.6}
TABLE = [{"rate": 1.0, "upto": 8.0}, {"rate": 0.8, "upto": 15.0}, {"rate": 0.6}]


@pytest.fixture(autouse=True)
async def _home(hass: HomeAssistant, freezer: FrozenDateTimeFactory, use_store: Any) -> None:
    freezer.move_to(NOON)
    await hass.config.async_set_time_zone("Europe/Dublin")
    hass.config.currency = "EUR"
    hass.config.country = "IE"


def _rates(hass: HomeAssistant) -> dict[str, Any]:
    entry = hass.config_entries.async_entries(DOMAIN)[0]
    (subentry,) = entry.subentries.values()
    return dict(subentry.data["manual"])


def _changes(hass: HomeAssistant) -> list[dict[str, Any]]:
    entry = hass.config_entries.async_entries(DOMAIN)[0]
    (subentry,) = entry.subentries.values()
    return list(subentry.data.get("rate_changes", []))


async def _call(hass: HomeAssistant, action: str, **data: Any) -> Any:
    entry = hass.config_entries.async_entries(DOMAIN)[0]
    return await hass.services.async_call(
        DOMAIN, action, {"config_entry_id": entry.entry_id, "utility": "Tank", **data},
        blocking=True, return_response=True,
    )


async def _menu_after(hass: HomeAssistant, *pages: tuple[str, dict[str, Any]]) -> Any:
    """Start a utility, fill each of *pages* from the menu and return the menu it leaves."""
    flows = hass.config_entries.flow
    result = await flows.async_init(DOMAIN, context={"source": SOURCE_USER})
    result = await flows.async_configure(result["flow_id"], {"service": "custom"})
    result = await flows.async_configure(result["flow_id"], {"name": "Tank", "unit": "m3"})
    result = await flows.async_configure(result["flow_id"], RATES)
    for page, answers in pages:
        result = await flows.async_configure(result["flow_id"], {"next_step_id": page})
        result = await flows.async_configure(result["flow_id"], answers)
    return flows, result


async def _open_changes(hass: HomeAssistant) -> Any:
    entry = hass.config_entries.async_entries(DOMAIN)[0]
    (subentry,) = entry.subentries.values()
    flows = hass.config_entries.subentries
    result = await flows.async_init(
        (entry.entry_id, "custom"),
        context={"source": SOURCE_RECONFIGURE, "subentry_id": subentry.subentry_id},
    )
    return flows, await flows.async_configure(result["flow_id"], {"next_step_id": "rate_changes"})


def test_steps_and_the_tier_table_say_the_same_thing() -> None:
    table = tiers_from(1.0, [THIRD, SECOND])

    assert table == TABLE
    assert steps_of({"tiers": table}) == [SECOND, THIRD]
    assert tiers_from(1.0, []) == []
    assert steps_of({}) == []


def test_the_base_price_and_the_first_tier_stay_the_same() -> None:
    held = {"base_rate": 1.0, "tiers": TABLE}

    moved = with_changes(held, {"base_rate": 1.2})
    table = [{"rate": 2.0, "upto": 5.0}, {"rate": 1.5}]
    replaced = with_changes(held, {"base_rate": 9.0, "tiers": table})
    cleared = with_changes(held, {"tiers": []})

    assert moved["tiers"][0] == {"rate": 1.2, "upto": 8.0}
    assert held["tiers"][0]["rate"] == 1.0
    assert replaced["base_rate"] == 2.0
    assert cleared == {"base_rate": 1.0}


async def test_price_steps_typed_at_setup_are_saved_as_a_tier_table(hass: HomeAssistant) -> None:
    await add_first(hass, "Tank", "m3", TYPICAL, THIRD, SECOND)

    rates = _rates(hass)
    assert rates["tiers"] == TABLE
    assert rates["base_rate"] == 1.0
    assert rates["periods"] == []


async def test_the_step_form_counts_in_the_unit_of_the_utility(hass: HomeAssistant) -> None:
    flows, result = await _menu_after(hass)

    result = await flows.async_configure(result["flow_id"], {"next_step_id": "utility_tier"})

    units = {
        str(key): field.config["unit_of_measurement"]
        for key, field in result["data_schema"].schema.items()
    }
    assert units == {"after": "m³", "rate": "EUR/m³"}


async def test_a_utility_has_timed_rates_or_price_steps_and_the_menu_offers_one_kind(
    hass: HomeAssistant,
) -> None:
    _flows, plain = await _menu_after(hass)
    _flows, timed = await _menu_after(hass, ("utility_period", NIGHT))
    flows, stepped = await _menu_after(hass, ("utility_tier", SECOND))

    assert plain["menu_options"] == ["utility_period", "utility_tier", "rate_add", "utility_usage"]
    assert timed["menu_options"] == ["utility_period", "utility_clear", "rate_add", "utility_usage"]
    assert stepped["menu_options"] == [
        "utility_tier", "utility_tier_clear", "rate_add", "utility_usage",
    ]
    cleared = await flows.async_configure(
        stepped["flow_id"], {"next_step_id": "utility_tier_clear"}
    )
    assert "utility_period" in cleared["menu_options"]


async def test_a_step_that_starts_where_another_does_is_refused(hass: HomeAssistant) -> None:
    flows, result = await _menu_after(hass, ("utility_tier", SECOND))

    result = await flows.async_configure(result["flow_id"], {"next_step_id": "utility_tier"})
    result = await flows.async_configure(result["flow_id"], {"after": 8.0, "rate": 0.5})

    assert result["step_id"] == "utility_tier"
    assert result["errors"] == {"base": "invalid_tariff"}


async def test_the_bill_prices_each_unit_at_the_step_it_falls_in(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    # small steps: a meter rise of over 100 units an hour is taken for a jump and left out
    steps = ({"after": 0.5, "rate": 0.8}, {"after": 1.0, "rate": 0.6})
    set_meter(hass, METER, 100.0, "m³")
    await add_first(hass, "Tank", "m3", {"import_energy_entity": METER}, *steps)

    set_meter(hass, METER, 100.75, "m³")
    await pass_minute(hass, freezer)

    bill = hass.states.get("sensor.tank_bill_so_far")
    price = hass.states.get("sensor.tank_price")
    assert bill is not None
    assert price is not None
    # 0.5 units at 1.0 and 0.25 at 0.8, and 14 days of standing charge at 0.1
    assert float(bill.state) == pytest.approx(0.5 + 0.2 + 1.4, abs=0.01)
    assert float(price.state) == pytest.approx(0.8)
    assert price.attributes["tier"] == 2
    assert price.attributes["tier_count"] == 3
    assert price.attributes["next_tier_price"] == pytest.approx(0.6)


async def test_set_rates_takes_a_tier_table_and_get_rates_gives_it_back(
    hass: HomeAssistant,
) -> None:
    await add_first(hass, "Tank", "m3", TYPICAL)

    await _call(hass, "set_rates", **{"from": "2026-12-01", "base_rate": 9.0, "tiers": TABLE})
    listed = await _call(hass, "get_rates")

    change = listed["rates"][1]["rates"]
    assert change["tiers"] == TABLE
    assert change["base_rate"] == 1.0
    assert "tiers" not in listed["rates"][0]["rates"]


async def test_a_later_change_copies_the_table_and_a_new_base_price_moves_its_first_tier(
    hass: HomeAssistant,
) -> None:
    await add_first(hass, "Tank", "m3", TYPICAL, SECOND, THIRD)

    await _call(hass, "set_rates", **{"from": "2026-12-01", "base_rate": 1.2})
    await _call(hass, "set_rates", **{"from": "2027-01-01", "tiers": []})

    december, january = (row["rates"] for row in _changes(hass))
    assert december["tiers"] == [{"rate": 1.2, "upto": 8.0}, *TABLE[1:]]
    assert "tiers" not in january
    assert january["base_rate"] == 1.2
    assert _rates(hass)["tiers"] == TABLE


@pytest.mark.parametrize(
    "change",
    [
        {"tiers": [{"rate": 1.0, "upto": 15.0}, {"rate": 0.8, "upto": 8.0}, {"rate": 0.6}]},
        {"tiers": [{"rate": 1.0, "upto": 8.0}, {"rate": 0.8, "upto": 15.0}]},
        {"periods": [NIGHT]},
    ],
    ids=["limits not rising", "last tier closed", "timed rate on a tier table"],
)
async def test_a_table_that_cannot_be_priced_is_refused(
    hass: HomeAssistant, change: dict[str, Any]
) -> None:
    await add_first(hass, "Tank", "m3", TYPICAL, SECOND)

    with pytest.raises(ServiceValidationError) as refused:
        await _call(hass, "set_rates", **{"from": "2026-12-01", **change})

    assert refused.value.translation_key == "invalid_tariff"
    assert _changes(hass) == []


async def test_a_price_change_shows_its_steps_and_saves_the_ones_added(
    hass: HomeAssistant,
) -> None:
    await add_first(hass, "Tank", "m3", TYPICAL, SECOND)
    flows, result = await _open_changes(hass)

    result = await flows.async_configure(result["flow_id"], {"next_step_id": "rate_add"})
    form = {**FORM, "start": "2026-12-01", "base_rate": 1.1, "edit_tiers": True}
    result = await flows.async_configure(result["flow_id"], form)
    assert result["step_id"] == "rate_tiers"
    assert result["description_placeholders"]["tiers"] == "After 8 m³: 0.8"
    assert result["menu_options"] == ["rate_tier_add", "rate_tier_clear", "rate_tier_done"]
    result = await flows.async_configure(result["flow_id"], {"next_step_id": "rate_tier_add"})
    result = await flows.async_configure(result["flow_id"], THIRD)
    result = await flows.async_configure(result["flow_id"], {"next_step_id": "rate_tier_done"})
    assert result["step_id"] == "rate_check"
    await flows.async_configure(result["flow_id"], {})

    (change,) = _changes(hass)
    assert change["from"] == "2026-12-01"
    assert change["rates"]["tiers"] == [{"rate": 1.1, "upto": 8.0}, *TABLE[1:]]
    assert change["rates"]["base_rate"] == 1.1
    assert _rates(hass)["tiers"] == TABLE[:1] + [{"rate": 0.8}]


async def test_a_price_change_can_drop_the_steps(hass: HomeAssistant) -> None:
    await add_first(hass, "Tank", "m3", TYPICAL, SECOND)
    flows, result = await _open_changes(hass)

    result = await flows.async_configure(result["flow_id"], {"next_step_id": "rate_add"})
    form = {**FORM, "start": "2026-12-01", "edit_tiers": True}
    result = await flows.async_configure(result["flow_id"], form)
    result = await flows.async_configure(result["flow_id"], {"next_step_id": "rate_tier_clear"})
    assert result["menu_options"] == ["rate_tier_add", "rate_tier_done"]
    assert result["description_placeholders"]["tiers"] == "None"
    result = await flows.async_configure(result["flow_id"], {"next_step_id": "rate_tier_done"})
    await flows.async_configure(result["flow_id"], {})

    (change,) = _changes(hass)
    assert "tiers" not in change["rates"]


async def test_a_price_change_takes_timed_rates_or_price_steps_not_both(
    hass: HomeAssistant,
) -> None:
    await add_first(hass, "Tank", "m3", TYPICAL, SECOND)
    flows, result = await _open_changes(hass)
    result = await flows.async_configure(result["flow_id"], {"next_step_id": "rate_add"})

    both = {**FORM, "start": "2026-12-01", "edit_timed": True, "edit_tiers": True}
    refused = await flows.async_configure(result["flow_id"], both)
    assert refused["errors"] == {"base": "timed_or_tiers"}

    timed = {**FORM, "start": "2026-12-01", "edit_timed": True}
    result = await flows.async_configure(result["flow_id"], timed)
    result = await flows.async_configure(result["flow_id"], {"next_step_id": "rate_timed_add"})
    result = await flows.async_configure(result["flow_id"], NIGHT)
    assert result["errors"] == {"base": "timed_or_tiers"}
    assert _changes(hass) == []


async def test_a_step_is_refused_on_a_price_change_that_has_timed_rates(
    hass: HomeAssistant,
) -> None:
    await add_first(hass, "Tank", "m3", TYPICAL, NIGHT)
    flows, result = await _open_changes(hass)
    result = await flows.async_configure(result["flow_id"], {"next_step_id": "rate_add"})

    form = {**FORM, "start": "2026-12-01", "edit_tiers": True}
    result = await flows.async_configure(result["flow_id"], form)
    result = await flows.async_configure(result["flow_id"], {"next_step_id": "rate_tier_add"})
    result = await flows.async_configure(result["flow_id"], SECOND)

    assert result["step_id"] == "rate_tier_add"
    assert result["errors"] == {"base": "timed_or_tiers"}


async def test_a_price_change_moved_to_another_day_keeps_its_own_steps(
    hass: HomeAssistant,
) -> None:
    await add_first(hass, "Tank", "m3", TYPICAL, SECOND)
    flows, result = await _open_changes(hass)
    result = await flows.async_configure(result["flow_id"], {"next_step_id": "rate_add"})
    form = {**FORM, "start": "2026-12-01", "base_rate": 5.0, "edit_tiers": True}
    result = await flows.async_configure(result["flow_id"], form)
    result = await flows.async_configure(result["flow_id"], {"next_step_id": "rate_tier_clear"})
    result = await flows.async_configure(result["flow_id"], {"next_step_id": "rate_tier_add"})
    result = await flows.async_configure(result["flow_id"], {"after": 3.0, "rate": 4.0})
    result = await flows.async_configure(result["flow_id"], {"next_step_id": "rate_tier_done"})
    result = await flows.async_configure(result["flow_id"], {})

    result = await flows.async_configure(result["flow_id"], {"next_step_id": "rate_pick"})
    result = await flows.async_configure(result["flow_id"], {"day": "2026-12-01"})
    moved = {**FORM, "start": "2026-11-20", "base_rate": 5.0, "remove": False}
    result = await flows.async_configure(result["flow_id"], moved)
    await flows.async_configure(result["flow_id"], {})

    (change,) = _changes(hass)
    assert change["from"] == "2026-11-20"
    assert change["rates"]["tiers"] == [{"rate": 5.0, "upto": 3.0}, {"rate": 4.0}]


async def test_a_price_change_moved_past_a_later_one_keeps_its_own_steps(
    hass: HomeAssistant,
) -> None:
    await add_first(hass, "Tank", "m3", TYPICAL, SECOND)
    own = [{"rate": 5.0, "upto": 3.0}, {"rate": 4.0}]
    await _call(hass, "set_rates", **{"from": "2026-12-01", "tiers": own})
    await _call(hass, "set_rates", **{"from": "2026-12-10", "tiers": []})
    flows, result = await _open_changes(hass)

    result = await flows.async_configure(result["flow_id"], {"next_step_id": "rate_pick"})
    result = await flows.async_configure(result["flow_id"], {"day": "2026-12-01"})
    moved = {**FORM, "start": "2026-12-15", "base_rate": 5.0, "remove": False}
    result = await flows.async_configure(result["flow_id"], moved)
    await flows.async_configure(result["flow_id"], {})

    middle, last = _changes(hass)
    assert (middle["from"], last["from"]) == ("2026-12-10", "2026-12-15")
    assert last["rates"]["tiers"] == own


@pytest.mark.parametrize("open_steps", [False, True])
async def test_a_change_added_before_a_later_one_saves_the_steps_its_page_started_from(
    hass: HomeAssistant, open_steps: bool
) -> None:
    await add_first(hass, "Tank", "m3", TYPICAL, SECOND)
    own = [{"rate": 5.0, "upto": 3.0}, {"rate": 4.0}]
    await _call(hass, "set_rates", **{"from": "2027-01-01", "tiers": own})
    flows, result = await _open_changes(hass)

    result = await flows.async_configure(result["flow_id"], {"next_step_id": "rate_add"})
    form = {**FORM, "start": "2026-12-01", "base_rate": 5.0, "edit_tiers": open_steps}
    result = await flows.async_configure(result["flow_id"], form)
    if open_steps:
        result = await flows.async_configure(result["flow_id"], {"next_step_id": "rate_tier_done"})
    await flows.async_configure(result["flow_id"], {})

    assert _changes(hass)[0]["from"] == "2026-12-01"
    assert _changes(hass)[0]["rates"]["tiers"] == own
