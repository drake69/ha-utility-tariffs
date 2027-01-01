"""The solar meters of the Energy dashboard, read into the history beside the meters chosen here.

They are not asked for again in the options: the Energy dashboard already names every set of panels.
With them and no meter for the whole home, the devices card works out what the home used. The
entry reloads when the list changes, so the accountant reads the new meters and fills their past.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from .const import DOMAIN, SERVICE_ELECTRICITY
from .energy_prefs import SOLAR, energy_prefs, is_kind

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant

ENERGY = "energy"


async def solar_meters(hass: HomeAssistant) -> list[str]:
    """The meter of each solar source on the Energy dashboard, none when it is not set up.

    Args:
        hass: the running Home Assistant.
    """
    if ENERGY not in hass.config.components:
        return []
    sources = (await energy_prefs(hass)).sources()
    return [
        source["stat_energy_from"]
        for source in sources
        if is_kind(source, SOLAR) and source.get("stat_energy_from")
    ]


async def async_watch_solar_meters(hass: HomeAssistant) -> None:
    """Reload an entry whose electricity history reads other solar meters than the dashboard's.

    Home Assistant has no way to stop listening, so this is called once and not for each entry.

    Args:
        hass: the running Home Assistant.
    """
    if ENERGY not in hass.config.components:
        return

    async def look() -> None:
        meters = await solar_meters(hass)
        for entry in hass.config_entries.async_loaded_entries(DOMAIN):
            followed = [
                coordinator.accountant.solar
                for coordinator in entry.runtime_data.values()
                if coordinator.service == SERVICE_ELECTRICITY and coordinator.accountant
            ]
            if any(solar != meters for solar in followed):
                hass.config_entries.async_schedule_reload(entry.entry_id)

    (await energy_prefs(hass)).listen(look)
