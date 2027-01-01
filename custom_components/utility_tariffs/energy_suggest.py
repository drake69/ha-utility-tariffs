"""Suggest the energy meters from the Energy dashboard, so setup needs only a confirmation."""

from __future__ import annotations

from typing import Any

from homeassistant.core import HomeAssistant

from .const import (
    CONF_BATTERY_CHARGE_ENERGY,
    CONF_BATTERY_DISCHARGE_ENERGY,
    CONF_EXPORT_ENERGY,
    CONF_IMPORT_ENERGY,
    CONF_SOLAR_ENERGY,
    SERVICE_GAS,
    SERVICE_WATER,
)
from .energy_prefs import BATTERY, GRID, SOLAR, energy_prefs, is_kind
from .history_meter import is_history, statistic_unit
from .units import GAS_VOLUME_UNITS


async def energy_dashboard_meters(hass: HomeAssistant) -> dict[str, str]:
    """The grid import and export, solar, and battery meters the Energy dashboard uses.

    Empty when the dashboard is not set up. The first meter of each kind is taken. The whole
    home's use is not stored there, so it is never suggested.
    """
    found: dict[str, str] = {}
    for source in (await energy_prefs(hass)).sources():
        if is_kind(source, GRID):
            _first(found, CONF_IMPORT_ENERGY, source, ("flow_from", "stat_energy_from"))
            _first(found, CONF_EXPORT_ENERGY, source, ("flow_to", "stat_energy_to"))
        elif is_kind(source, BATTERY):
            found.setdefault(CONF_BATTERY_DISCHARGE_ENERGY, source.get("stat_energy_from", ""))
            found.setdefault(CONF_BATTERY_CHARGE_ENERGY, source.get("stat_energy_to", ""))
        elif is_kind(source, SOLAR):
            found.setdefault(CONF_SOLAR_ENERGY, source.get("stat_energy_from", ""))
    return {key: value for key, value in found.items() if value}


# The units the bill can read of each one-meter service, as a sensor names them.
_UNITS = {
    SERVICE_GAS: ("kWh", "MJ", "GJ", *GAS_VOLUME_UNITS),
    SERVICE_WATER: ("m\u00b3", "L", "ft\u00b3", "CCF", "gal"),
}


async def one_meter_dashboard_meter(hass: HomeAssistant, service: str) -> dict[str, str]:
    """The Energy dashboard's gas or water meter, when it counts in a unit the bill reads."""
    for source in (await energy_prefs(hass)).sources():
        entity = source.get("stat_energy_from", "") if is_kind(source, service) else ""
        if is_history(entity) and await statistic_unit(hass, entity) in _UNITS[service]:
            return {CONF_IMPORT_ENERGY: entity}
        state = hass.states.get(entity) if entity else None
        if state is not None and state.attributes.get("unit_of_measurement") in _UNITS[service]:
            return {CONF_IMPORT_ENERGY: entity}
    return {}


def _first(
    found: dict[str, str], key: str, source: dict[str, Any], where: tuple[str, str]
) -> None:
    """Keep the first meter found for *key*.

    A grid source names its meters itself. One saved by an older Home Assistant holds them in
    lists, `flow_from` and `flow_to`. A source with only an export meter names no import meter."""
    flows, field = where
    meters = [source.get(field), *(flow.get(field) for flow in source.get(flows) or [])]
    meter = next((name for name in meters if name), None)
    if meter:
        found.setdefault(key, meter)

