"""The automation triggers for the cheapest and most expensive time of a day."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from pathlib import Path

from freezegun.api import FrozenDateTimeFactory
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import (
    async_fire_time_changed,
    async_mock_service,
)

from tests.support.fuel import setup_fuel


async def _stop(hass: HomeAssistant) -> None:
    """Turn the automations off, which detaches their triggers and timers."""
    await hass.services.async_call("automation", "turn_off", {"entity_id": "all"}, blocking=True)


async def _automate(hass: HomeAssistant, trigger: str, **options: object) -> list[ServiceCall]:
    calls = async_mock_service(hass, "test", "run")
    assert await async_setup_component(hass, "automation", {"automation": {
        "trigger": {"trigger": f"utility_tariffs.{trigger}", "options": options},
        "action": {"action": "test.run", "data": {
            "start": "{{ trigger.start }}", "price": "{{ trigger.price }}",
        }},
    }})
    await hass.async_block_till_done()
    return calls


async def _run_to(hass: HomeAssistant, freezer: FrozenDateTimeFactory, until: datetime) -> None:
    """Pass every half hour to *until*, a minute check at each."""
    moment = datetime.now(timezone.utc)
    while moment < until:
        moment += timedelta(minutes=30)
        freezer.move_to(moment)
        async_fire_time_changed(hass, moment)
        await hass.async_block_till_done()


async def test_the_cheapest_time_runs_once_a_day_with_no_setup(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, use_store: Callable[..., Path]
) -> None:
    freezer.move_to(datetime(2026, 11, 14, 12, tzinfo=timezone.utc))
    await setup_fuel(hass)
    calls = await _automate(hass, "cheapest_period_started")

    await _run_to(hass, freezer, datetime(2026, 11, 16, 12, tzinfo=timezone.utc))

    assert [call.data["start"][:10] for call in calls] == ["2026-11-15", "2026-11-16"]
    assert {float(call.data["price"]) for call in calls} == {0.15}
    await _stop(hass)


async def test_the_end_and_the_dearest_time_run_too(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, use_store: Callable[..., Path]
) -> None:
    freezer.move_to(datetime(2026, 11, 14, 0, 0, tzinfo=timezone.utc))
    await setup_fuel(hass)
    ended = await _automate(hass, "dearest_period_ended", duration={"hours": 2})

    await _run_to(hass, freezer, datetime(2026, 11, 14, 23, 30, tzinfo=timezone.utc))

    assert len(ended) == 1
    assert float(ended[0].data["price"]) == 0.3
    await _stop(hass)


async def test_a_utility_that_is_not_followed_never_runs(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, use_store: Callable[..., Path]
) -> None:
    freezer.move_to(datetime(2026, 11, 14, 12, tzinfo=timezone.utc))
    await setup_fuel(hass)
    calls = await _automate(hass, "cheapest_period_started", service="gas")

    await _run_to(hass, freezer, datetime(2026, 11, 15, 12, tzinfo=timezone.utc))

    assert calls == []
    await _stop(hass)
