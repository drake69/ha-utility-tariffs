"""Suggest the energy meters from the Energy dashboard, so setup needs only a confirmation."""

from __future__ import annotations

from typing import Any

from homeassistant.core import HomeAssistant

from .const import (
    CONF_BATTERY_CHARGE_ENERGY,
    CONF_BATTERY_DISCHARGE_ENERGY,
    CONF_EXPORT_ENERGY,
    CONF_IMPORT_ENERGY,
    SERVICE_GAS,
    SERVICE_WATER,
)
from .history_meter import is_history, statistic_unit
from .units import GAS_VOLUME_UNITS


async def energy_dashboard_meters(hass: HomeAssistant) -> dict[str, str]:
    """The grid import and export, and battery discharge, meters the Energy dashboard uses.

    Empty when the dashboard is not set up. The first meter of each kind is taken. The whole
    home's use is not stored there, so it is never suggested.
    """
    sources = await _sources(hass)
    found: dict[str, str] = {}
    for source in sources:
        if source.get("type") == "grid":
            _first(found, CONF_IMPORT_ENERGY, source, ("flow_from", "stat_energy_from"))
            _first(found, CONF_EXPORT_ENERGY, source, ("flow_to", "stat_energy_to"))
        elif source.get("type") == "battery":
            found.setdefault(CONF_BATTERY_DISCHARGE_ENERGY, source.get("stat_energy_from", ""))
            found.setdefault(CONF_BATTERY_CHARGE_ENERGY, source.get("stat_energy_to", ""))
    return {key: value for key, value in found.items() if value}


# The units the bill can read of each one-meter service, as a sensor names them.
_UNITS = {
    SERVICE_GAS: ("kWh", "MJ", "GJ", *GAS_VOLUME_UNITS),
    SERVICE_WATER: ("m\u00b3", "L", "ft\u00b3", "CCF", "gal"),
}


async def one_meter_dashboard_meter(hass: HomeAssistant, service: str) -> dict[str, str]:
    """The Energy dashboard's gas or water meter, when it counts in a unit the bill reads."""
    for source in await _sources(hass):
        entity = source.get("stat_energy_from", "") if source.get("type") == service else ""
        if is_history(entity) and await statistic_unit(hass, entity) in _UNITS[service]:
            return {CONF_IMPORT_ENERGY: entity}
        state = hass.states.get(entity) if entity else None
        if state is not None and state.attributes.get("unit_of_measurement") in _UNITS[service]:
            return {CONF_IMPORT_ENERGY: entity}
    return {}


async def _sources(hass: HomeAssistant) -> list[dict[str, Any]]:
    # Imported here so the tariff sensors work in a home without the energy integration.
    from homeassistant.components.energy.data import async_get_manager  # noqa: PLC0415

    manager = await async_get_manager(hass)
    saved: Any = manager.data or {}
    return list(saved.get("energy_sources", []))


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

