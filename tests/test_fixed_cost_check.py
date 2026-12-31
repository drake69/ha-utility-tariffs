"""The notice about a standing charge the Energy dashboard counts twice."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.core import HomeAssistant
from homeassistant.helpers import issue_registry as ir

from custom_components.utility_tariffs.const import CONF_IMPORT_ENERGY
from custom_components.utility_tariffs.cost_statistics import statistic_id
from tests.support.fuel import NOON, coordinator_of, setup_fuel, subentry_id
from tests.support.meters import METER


class Manager:
    """The part of the Energy dashboard's manager this reads, with the settings of 2027.1."""

    def __init__(self) -> None:
        self.data: dict[str, Any] | None = None
        self._listeners: list[Callable[[], Awaitable[None]]] = []

    def async_listen_updates(self, listener: Callable[[], Awaitable[None]]) -> None:
        self._listeners.append(listener)

    @staticmethod
    def default_preferences() -> dict[str, Any]:
        return {"sources": [], "devices": [], "fixed_costs": []}

    async def save(self, cost: str | None, *fixed: tuple[str, str]) -> None:
        """Save one grid connection with its cost, and fixed costs as (resource, name)."""
        self.data = {
            "sources": [{
                "resource": "electricity", "type": "meter", "stat_energy_from": METER,
                "stat_cost": cost,
            }],
            "devices": [],
            "fixed_costs": [{"resource": resource, "name": name} for resource, name in fixed],
        }
        for listener in self._listeners:
            await listener()


@pytest.fixture(autouse=True)
def _enable_custom_integrations(recorder_mock: object, enable_custom_integrations: None) -> None:
    """Start the recorder before `hass`."""


@pytest.fixture
def energy(hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch) -> Manager:
    manager = Manager()

    async def found(_hass: HomeAssistant) -> Manager:
        return manager

    monkeypatch.setattr("homeassistant.components.energy.data.async_get_manager", found)
    hass.config.components.add("energy")
    return manager


async def _follow(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, options: dict[str, Any]
) -> tuple[str, Callable[[], ir.IssueEntry | None]]:
    """Follow a plan. The id of its cost, and a way to look for the notice."""
    freezer.move_to(NOON)
    entry = await setup_fuel(hass, options=options)
    issue = f"standing_charge_twice_{subentry_id(entry)}"
    return (
        statistic_id(coordinator_of(entry).fuel.store_key, "import"),
        lambda: ir.async_get(hass).async_get_issue("utility_tariffs", issue),
    )


async def test_a_fixed_cost_beside_our_cost_raises_a_notice_that_clears(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, use_store: Callable[..., Path],
    energy: Manager,
) -> None:
    ours, notice = await _follow(hass, freezer, {CONF_IMPORT_ENERGY: METER})
    assert notice() is None

    await energy.save(ours, ("electricity", "Daily charge"), ("gas", "Gas charge"))
    raised = notice()
    assert raised is not None
    assert raised.translation_placeholders is not None
    assert raised.translation_placeholders["costs"] == "Daily charge"

    await energy.save(ours, ("gas", "Gas charge"))
    assert notice() is None


async def test_the_notice_is_raised_at_the_start_too(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, use_store: Callable[..., Path],
    energy: Manager,
) -> None:
    ours, notice = await _follow(hass, freezer, {CONF_IMPORT_ENERGY: METER})
    entry = hass.config_entries.async_entries("utility_tariffs")[0]
    await hass.config_entries.async_unload(entry.entry_id)
    await energy.save(ours, ("electricity", "Daily charge"))
    assert notice() is None

    await hass.config_entries.async_setup(entry.entry_id)
    assert notice() is not None


async def test_a_fixed_cost_beside_another_cost_is_right(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, use_store: Callable[..., Path],
    energy: Manager,
) -> None:
    _ours, notice = await _follow(hass, freezer, {CONF_IMPORT_ENERGY: METER})

    await energy.save(None, ("electricity", "Daily charge"))

    assert notice() is None


async def test_a_plan_with_no_meter_writes_no_cost_to_count_twice(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, use_store: Callable[..., Path],
    energy: Manager,
) -> None:
    ours, notice = await _follow(hass, freezer, {})

    await energy.save(ours, ("electricity", "Daily charge"))

    assert notice() is None
