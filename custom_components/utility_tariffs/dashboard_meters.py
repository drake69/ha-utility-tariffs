"""The Energy dashboard's meters, read into the history where the options name none.

The Energy dashboard already names the grid's export meter, every set of solar panels and every
battery, so a home should not have to name them again. Each meter an option leaves empty is taken
from there, all of a kind added together: two sets of panels or four batteries fill one series.
A meter chosen in the options is kept, so a home that chose another one sees nothing change. The
import meter is never taken: choosing it is what starts the history and the bill. The entry
reloads when the dashboard changes, so the accountant reads the new meters and fills their past.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import TYPE_CHECKING, Any

from .const import (
    CONF_BATTERY_CHARGE_ENERGY,
    CONF_BATTERY_DISCHARGE_ENERGY,
    CONF_EXPORT_ENERGY,
    DOMAIN,
    SERVICE_ELECTRICITY,
    SOLAR_METERS,
)
from .energy_prefs import BATTERY, GRID, SOLAR, energy_prefs, is_kind

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant

    from .coordinator import TariffCoordinator

ENERGY = "energy"
# The options the Energy dashboard can fill, in the order they are read.
DASHBOARD_KEYS = (
    CONF_EXPORT_ENERGY, CONF_BATTERY_DISCHARGE_ENERGY, CONF_BATTERY_CHARGE_ENERGY, SOLAR_METERS,
)
# Where each kind of source names the meter of each option: the kind, the field, and the list a
# grid source saved by an older Home Assistant holds its meters in.
_FIELDS: dict[str, tuple[str, str, str | None]] = {
    CONF_EXPORT_ENERGY: (GRID, "stat_energy_to", "flow_to"),
    CONF_BATTERY_DISCHARGE_ENERGY: (BATTERY, "stat_energy_from", None),
    CONF_BATTERY_CHARGE_ENERGY: (BATTERY, "stat_energy_to", None),
    SOLAR_METERS: (SOLAR, "stat_energy_from", None),
}


def meters_of_sources(sources: Sequence[Mapping[str, Any]]) -> dict[str, list[str]]:
    """Each meter the Energy dashboard's sources name, by the option it would fill.

    Args:
        sources: the Energy dashboard's sources, in either form `energy_prefs` reads.
    """
    found: dict[str, list[str]] = {key: [] for key in DASHBOARD_KEYS}
    for key, (kind, field, old_list) in _FIELDS.items():
        for source in sources:
            if not is_kind(source, kind):
                continue
            older = source.get(old_list) or [] if old_list else []
            for meter in (source.get(field), *(flow.get(field) for flow in older)):
                if meter and meter not in found[key]:
                    found[key].append(meter)
    return found


def filled(options: Mapping[str, Any], found: Mapping[str, list[str]]) -> dict[str, list[str]]:
    """The dashboard's meters for each option the fuel leaves empty, none for one it sets.

    Args:
        options: the fuel's options.
        found: the dashboard's meters, from `meters_of_sources`.
    """
    return {key: list(found.get(key, [])) for key in DASHBOARD_KEYS if not options.get(key)}


async def dashboard_meters(hass: HomeAssistant) -> dict[str, list[str]]:
    """The meters the Energy dashboard names, none when it is not set up.

    Args:
        hass: the running Home Assistant.
    """
    if ENERGY not in hass.config.components:
        return meters_of_sources([])
    return meters_of_sources((await energy_prefs(hass)).sources())


def _reads_other(coordinator: TariffCoordinator, found: Mapping[str, list[str]]) -> bool:
    """Whether an electricity history reads other dashboard meters than it would now."""
    accountant = coordinator.accountant
    if coordinator.service != SERVICE_ELECTRICITY or accountant is None:
        return False
    wanted = filled(coordinator.fuel.options, found)
    return any(accountant.meters_of(key) != meters for key, meters in wanted.items())


async def async_watch_dashboard_meters(hass: HomeAssistant) -> None:
    """Reload an entry whose electricity history reads other meters than the dashboard's.

    Home Assistant has no way to stop listening, so this is called once and not for each entry.

    Args:
        hass: the running Home Assistant.
    """
    if ENERGY not in hass.config.components:
        return

    async def look() -> None:
        found = await dashboard_meters(hass)
        for entry in hass.config_entries.async_loaded_entries(DOMAIN):
            if any(_reads_other(one, found) for one in entry.runtime_data.values()):
                hass.config_entries.async_schedule_reload(entry.entry_id)

    (await energy_prefs(hass)).listen(look)
