"""The price alert blueprints run their actions when the rating reaches the chosen levels."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import async_mock_service

from tests.helpers import ROOT

SOURCE = ROOT / "blueprints" / "automation" / "utility_tariffs"
RATING = "sensor.tariff_import_price_rating"
PRICE = "sensor.tariff_import_price"


async def _use(
    hass: HomeAssistant, name: str, sensors: dict[str, object] | None = None, **inputs: object
) -> list:
    target = Path(hass.config.path("blueprints/automation/utility_tariffs"))
    target.mkdir(parents=True, exist_ok=True)
    shutil.copy(SOURCE / name, target / name)
    hass.states.async_set(RATING, "normal")
    hass.states.async_set(PRICE, "0.31")
    calls = async_mock_service(hass, "test", "notify")
    assert await async_setup_component(
        hass,
        "automation",
        {
            "automation": {
                "use_blueprint": {
                    "path": f"utility_tariffs/{name}",
                    "input": {
                        **(sensors or {"rating_sensor": RATING, "price_sensor": PRICE}),
                        "actions": [{"action": "test.notify", "data": {"text": "{{ message }}"}}],
                        **inputs,
                    },
                }
            }
        },
    )
    await hass.async_block_till_done()
    return calls


async def _use_peak(hass: HomeAssistant, **inputs: object) -> list:
    warning = "binary_sensor.tariff_peak_demand_warning"
    hass.states.async_set(warning, "off")
    return await _use(
        hass, "peak_demand.yaml", {"warning_sensor": warning, "wait": {"minutes": 0}, **inputs}
    )


def _warn(hass: HomeAssistant, extra_cost: float) -> None:
    hass.states.async_set("binary_sensor.tariff_peak_demand_warning", "on", {
        "extra_cost": extra_cost, "currency": "EUR", "stay_under_kw": 2.1,
        "interval_end": "2026-11-14T18:30:00+00:00",
    })


async def test_the_peak_alert_says_what_it_costs_and_what_to_stay_under(
    hass: HomeAssistant,
) -> None:
    await hass.config.async_set_time_zone("Europe/Dublin")
    calls = await _use_peak(hass)

    _warn(hass, 12.4)
    await hass.async_block_till_done()

    assert [call.data["text"] for call in calls] == [
        "You are heading for a new peak that adds 12.4 EUR to the bill. "
        "Stay under 2.1 kW until 18:30 to avoid it."
    ]


async def test_the_peak_alert_skips_a_cost_below_the_one_chosen(hass: HomeAssistant) -> None:
    calls = await _use_peak(hass, minimum_cost=5)

    _warn(hass, 4.9)
    await hass.async_block_till_done()

    assert not calls


@pytest.mark.parametrize("name", ["low_price.yaml", "high_price.yaml"])
async def test_a_blueprint_is_a_valid_automation_blueprint(hass: HomeAssistant, name: str) -> None:
    await _use(hass, name)

    assert hass.states.async_entity_ids("automation")


async def test_the_low_price_alert_runs_when_the_rating_falls_to_a_chosen_level(
    hass: HomeAssistant,
) -> None:
    calls = await _use(hass, "low_price.yaml")

    hass.states.async_set(RATING, "high")
    await hass.async_block_till_done()
    assert not calls

    hass.states.async_set(PRICE, "0.08")
    hass.states.async_set(RATING, "very_low")
    await hass.async_block_till_done()

    assert len(calls) == 1
    assert calls[0].data["text"] == "Electricity is cheap now: the price is 0.08 (very low)."


async def test_the_high_price_alert_ignores_a_level_that_was_not_chosen(
    hass: HomeAssistant,
) -> None:
    calls = await _use(hass, "high_price.yaml")

    hass.states.async_set(RATING, "high")
    await hass.async_block_till_done()
    assert not calls

    hass.states.async_set(RATING, "very_high")
    await hass.async_block_till_done()
    assert len(calls) == 1
    assert "dear now" in calls[0].data["text"]


async def test_the_levels_are_the_users_to_choose(hass: HomeAssistant) -> None:
    calls = await _use(hass, "high_price.yaml", levels=["high", "very_high"])

    hass.states.async_set(RATING, "high")
    await hass.async_block_till_done()

    assert len(calls) == 1
