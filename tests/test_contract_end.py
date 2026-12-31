"""The end of the household's own contract: the option, the sensor and the two repairs."""

from __future__ import annotations

from collections.abc import Callable
from datetime import date
from pathlib import Path

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.core import HomeAssistant
from homeassistant.helpers import issue_registry as ir

from custom_components.utility_tariffs.const import DOMAIN
from custom_components.utility_tariffs.contract import contract_end
from tests.options_support import configure
from tests.support.fuel import options_of, setup_fuel, subentry_id

ENTITY = "sensor.electricity_tariff_contract_end"
ENDS = {"contract_ends_on": "2027-03-31"}


def _raised(hass: HomeAssistant) -> set[str]:
    return {
        issue_id.rsplit("_", 1)[0]
        for (domain, issue_id) in ir.async_get(hass).issues
        if domain == DOMAIN and issue_id.startswith("contract_")
    }


def _noon(day: str) -> str:
    return f"{day} 12:00:00+00:00"


@pytest.mark.parametrize(
    ("day", "raised"),
    [
        ("2027-02-28", set()),  # 31 days before
        ("2027-03-01", {"contract_ending"}),  # 30 days before
        ("2027-03-31", {"contract_ending"}),  # the last day is still covered
        ("2027-04-01", {"contract_ended"}),
    ],
)
async def test_a_repair_comes_thirty_days_before_and_another_after_the_end(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, use_store: Callable[..., Path],
    day: str, raised: set[str],
) -> None:
    freezer.move_to(_noon(day))
    await setup_fuel(hass, options=ENDS)

    assert _raised(hass) == raised


async def test_the_reminder_comes_as_early_as_chosen(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, use_store: Callable[..., Path]
) -> None:
    freezer.move_to(_noon("2027-02-15"))
    entry = await setup_fuel(hass, options={**ENDS, "contract_reminder_days": 60})

    issue = ir.async_get(hass).async_get_issue(DOMAIN, f"contract_ending_{subentry_id(entry)}")
    assert issue is not None and issue.translation_placeholders is not None
    assert issue.translation_placeholders["date"] == "2027-03-31"
    state = hass.states.get(ENTITY)
    assert state is not None and state.state == "2027-03-31"
    assert state.attributes["days_left"] == 44
    assert state.attributes["remind_on"] == "2027-01-30"


async def test_a_home_with_no_end_day_has_no_sensor_and_no_repair(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, use_store: Callable[..., Path]
) -> None:
    freezer.move_to(_noon("2027-03-15"))
    await setup_fuel(hass)

    assert hass.states.get(ENTITY) is None
    assert _raised(hass) == set()


async def test_clearing_the_day_on_the_bills_page_takes_the_sensor_and_the_repair_away(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, use_store: Callable[..., Path]
) -> None:
    freezer.move_to(_noon("2027-03-15"))
    entry = await setup_fuel(hass, options=ENDS)
    assert _raised(hass) == {"contract_ending"}

    await configure(hass, entry.entry_id, bills={})
    await hass.async_block_till_done()

    assert "contract_ends_on" not in options_of(entry)
    assert _raised(hass) == set()


async def test_the_bills_page_saves_the_day_and_a_whole_number_of_days(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, use_store: Callable[..., Path]
) -> None:
    freezer.move_to(_noon("2026-11-14"))
    entry = await setup_fuel(hass)

    await configure(hass, entry.entry_id, bills={**ENDS, "contract_reminder_days": 45.0})
    await hass.async_block_till_done()

    saved = options_of(entry)
    assert saved["contract_ends_on"] == "2027-03-31"
    assert repr(saved["contract_reminder_days"]) == "45"
    assert hass.states.get(ENTITY) is not None


def test_a_day_that_is_not_a_date_is_no_end() -> None:
    assert contract_end({"contract_ends_on": "soon"}) is None


def test_no_days_are_left_once_it_has_ended() -> None:
    end = contract_end(ENDS)
    assert end is not None
    assert end.days_left(date(2027, 4, 9)) == 0
