"""Says when the Energy dashboard counts a standing charge twice.

Home Assistant 2027.1 has fixed costs in the energy settings. Our import cost statistic already has
the standing charge in it, so a fixed cost for the same resource is likely to be that charge again.
It can also be for something the plan does not hold, so this only asks the household to look.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from .const import DOMAIN
from .cost_statistics import standing_charge, statistic_id
from .energy_prefs import EnergyPrefs, energy_prefs

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant

    from .coordinator import TariffCoordinator

ENERGY = "energy"


async def async_watch_fixed_costs(hass: HomeAssistant) -> None:
    """Look again each time the energy settings are saved.

    Home Assistant has no way to stop listening, so this is called once and not for each entry.
    """
    if ENERGY not in hass.config.components:
        return

    async def look() -> None:
        for entry in hass.config_entries.async_loaded_entries(DOMAIN):
            await async_check_fixed_costs(hass, list(entry.runtime_data.values()))

    (await energy_prefs(hass)).listen(look)


async def async_check_fixed_costs(
    hass: HomeAssistant, coordinators: list[TariffCoordinator]
) -> None:
    """Raise or clear the repair of each tariff."""
    if ENERGY not in hass.config.components:
        return
    prefs = await energy_prefs(hass)
    for coordinator in coordinators:
        coordinator.repairs.set_counted_twice(_counted_twice(prefs, coordinator))


def _counted_twice(prefs: EnergyPrefs, coordinator: TariffCoordinator) -> list[str]:
    """The names of the fixed costs beside our cost, when it has a standing charge in it."""
    if coordinator.cost_stats is None or not standing_charge(coordinator.data):
        return []
    ours = statistic_id(coordinator.fuel.store_key, "import")
    resources = {s.get("resource") for s in prefs.sources() if s.get("stat_cost") == ours}
    return [cost["name"] for cost in prefs.fixed_costs() if cost["resource"] in resources]
