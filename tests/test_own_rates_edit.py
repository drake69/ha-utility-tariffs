"""Changing typed-in rates: the change is saved, and it has a first day."""

from __future__ import annotations

from collections.abc import Callable
from datetime import date
from pathlib import Path
from typing import Any

from freezegun.api import FrozenDateTimeFactory
from homeassistant.config_entries import SOURCE_RECONFIGURE
from homeassistant.core import HomeAssistant

from custom_components.utility_tariffs.const import CONF_PAST_PLANS, CONF_SWITCH_DAY, DOMAIN
from custom_components.utility_tariffs.plan_memory import plans_to_remember
from custom_components.utility_tariffs.plan_steps import PLAN_KEYS
from tests.options_support import open_menu
from tests.support.fuel import NOON, setup_fuel, subentry_of
from tests.support.manual import BASE

RATES = {**BASE, "discount_months": 0, "timezone": "Europe/Dublin", "periods": []}
OWN = {"manual": RATES, "name": "My plan", "entity_key": "manual"}
FORM = dict(BASE)


def _defaults(result: Any) -> dict[str, Any]:
    return {str(key): key.default() for key in result["data_schema"].schema}


async def _setup(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> Any:
    freezer.move_to(NOON)
    return await setup_fuel(hass, OWN)


async def _choose_own_rates(flow: Any, result: Any) -> Any:
    assert result["step_id"] == "manual_template"
    return await flow.async_configure(result["flow_id"], {"template": "blank"})


async def _reconfigure_form(hass: HomeAssistant, entry: Any) -> Any:
    flow = hass.config_entries.flow
    result = await flow.async_init(
        DOMAIN, context={"source": SOURCE_RECONFIGURE, "entry_id": entry.entry_id}
    )
    result = await flow.async_configure(result["flow_id"], {"country": "IE"})
    result = await flow.async_configure(result["flow_id"], {"tariff": "Type in my own rates"})
    return await _choose_own_rates(flow, result)


async def _finish(flow: Any, result: Any, **changes: Any) -> Any:
    """Send the base form with *changes*, then Finish on the timed rates menu."""
    result = await flow.async_configure(result["flow_id"], {**FORM, **changes})
    return await flow.async_configure(result["flow_id"], {"next_step_id": "manual_done"})


async def test_new_rates_from_a_day_keep_the_old_ones_for_earlier_days(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, use_store: Callable[..., Path]
) -> None:
    entry = await _setup(hass, freezer)
    flow = hass.config_entries.flow
    result = await _finish(flow, await _reconfigure_form(hass, entry), base_rate=0.4)

    assert result["step_id"] == "rates_day"
    result = await flow.async_configure(
        result["flow_id"], {CONF_SWITCH_DAY: "2027-01-01", "correction": False}
    )
    assert result["errors"] == {CONF_SWITCH_DAY: "day_in_future"}
    await flow.async_configure(
        result["flow_id"], {CONF_SWITCH_DAY: "2026-11-10", "correction": False}
    )
    await hass.async_block_till_done()

    data = subentry_of(entry).data
    [before] = data[CONF_PAST_PLANS]
    assert (before["manual"]["base_rate"], before[CONF_SWITCH_DAY]) == (0.30, "2026-11-10")
    assert data["manual"]["base_rate"] == 0.4


async def test_a_correction_applies_to_every_day(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, use_store: Callable[..., Path]
) -> None:
    entry = await _setup(hass, freezer)
    flow = hass.config_entries.flow
    result = await _finish(flow, await _reconfigure_form(hass, entry), base_rate=0.31)
    await flow.async_configure(
        result["flow_id"], {CONF_SWITCH_DAY: "2026-11-14", "correction": True}
    )
    await hass.async_block_till_done()

    assert subentry_of(entry).data["manual"]["base_rate"] == 0.31
    assert CONF_PAST_PLANS not in subentry_of(entry).data


async def test_a_new_name_alone_asks_for_no_day(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, use_store: Callable[..., Path]
) -> None:
    entry = await _setup(hass, freezer)
    flow = hass.config_entries.flow
    result = await _finish(flow, await _reconfigure_form(hass, entry), name="Renamed")
    await hass.async_block_till_done()

    assert result["reason"] == "reconfigure_successful"
    assert subentry_of(entry).data["name"] == "Renamed"


async def test_configure_saves_changed_rates_from_a_day(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, use_store: Callable[..., Path]
) -> None:
    entry = await _setup(hass, freezer)
    menu = await open_menu(hass, entry.entry_id)
    flow, flow_id = hass.config_entries.options, menu["flow_id"]
    await flow.async_configure(flow_id, {"next_step_id": "tariff_electricity"})
    await flow.async_configure(flow_id, {"next_step_id": "country"})
    await flow.async_configure(flow_id, {"country": "IE"})
    result = await flow.async_configure(flow_id, {"tariff": "Type in my own rates"})
    result = await _choose_own_rates(flow, result)
    result = await _finish(flow, result, export_rate=0.08)
    assert result["step_id"] == "rates_day"
    result = await flow.async_configure(
        flow_id, {CONF_SWITCH_DAY: "2026-11-01", "correction": False}
    )
    await hass.async_block_till_done()

    assert result["step_id"] == "init"
    data = subentry_of(entry).data
    assert data["manual"]["export_rate"] == 0.08
    assert data[CONF_PAST_PLANS][0]["manual"]["export_rate"] == 0.19
    flow.async_abort(flow_id)
    await hass.config_entries.async_unload(entry.entry_id)


def test_changing_the_same_day_again_keeps_the_plan_from_before_it() -> None:
    first = {**OWN, CONF_PAST_PLANS: []}
    rows = plans_to_remember(first, _day(10), PLAN_KEYS)
    second = {**OWN, "manual": {**RATES, "base_rate": 0.4}, CONF_PAST_PLANS: rows}

    [row] = plans_to_remember(second, _day(10), PLAN_KEYS)

    assert (row["manual"]["base_rate"], row[CONF_SWITCH_DAY]) == (0.30, "2026-11-10")


def _day(number: int) -> date:
    return date(2026, 11, number)
