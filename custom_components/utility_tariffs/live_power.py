"""The power sensors of the Energy dashboard, for the live picture of the home.

A meter that counts energy in steps tells its power some minutes late, each by its own delay, so
the powers of the grid, the battery and the home do not add up. Power sensors all tell the same
moment.
A picture only: nothing that books or prices energy reads them.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from .const import (
    CONF_BATTERY_DISCHARGE_ENERGY,
    CONF_IMPORT_ENERGY,
    DOMAIN,
    SERVICE_ELECTRICITY,
)
from .energy_prefs import BATTERY, GRID, SOLAR, energy_prefs, is_kind
from .history_meter import is_history

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant

    from .coordinator import TariffCoordinator


async def live_power(
    hass: HomeAssistant, coordinator: TariffCoordinator
) -> dict[str, list[str]] | None:
    """The power sensors of the grid, solar and the battery, or None unless all of them have one.

    One source with no power sensor would be missing from the sum, so the meters are then read as
    before. So they are with several grid connections, or a battery the dashboard does not know."""
    if coordinator.service != SERVICE_ELECTRICITY or coordinator.accountant is None:
        return None
    sources = (await energy_prefs(hass)).sources()
    if _our_grid(hass, sources, coordinator) is None:
        return None
    if CONF_BATTERY_DISCHARGE_ENERGY in coordinator.fuel.options and not any(
        is_kind(source, BATTERY) for source in sources
    ):
        return None
    found: dict[str, list[str]] = {}
    for kind in (GRID, SOLAR, BATTERY):
        sensors = [source.get("stat_rate") for source in sources if is_kind(source, kind)]
        named = [sensor for sensor in sensors if sensor and not is_history(sensor)]
        if len(named) != len(sensors):
            return None
        found[kind] = named
    return found


async def grid_power(hass: HomeAssistant, coordinator: TariffCoordinator) -> str | None:
    """The power sensor of the one grid connection, or None when it has none or is not this home's
    meter."""
    grid = _our_grid(hass, (await energy_prefs(hass)).sources(), coordinator)
    return None if grid is None else grid.get("stat_rate")


def _our_grid(
    hass: HomeAssistant, sources: list[dict[str, Any]], coordinator: TariffCoordinator
) -> dict[str, Any] | None:
    grids = [source for source in sources if is_kind(source, GRID)]
    return grids[0] if len(grids) == 1 and _is_ours(hass, grids[0], coordinator) else None


def _is_ours(hass: HomeAssistant, grid: dict[str, Any], coordinator: TariffCoordinator) -> bool:
    """Whether a grid connection is the one this tariff follows: it reads the same meter, or no
    other electricity tariff here has a meter it could belong to."""
    if grid.get("stat_energy_from") == coordinator.fuel.options.get(CONF_IMPORT_ENERGY):
        return True
    metered = [
        other
        for entry in hass.config_entries.async_loaded_entries(DOMAIN)
        for other in entry.runtime_data.values()
        if other.service == SERVICE_ELECTRICITY and other.accountant is not None
    ]
    return metered == [coordinator]
