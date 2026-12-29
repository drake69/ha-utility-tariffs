"""The devices to cost: the Energy dashboard's own list, with what is hidden here kept beside it.

Home Assistant's Energy dashboard holds the list of individual devices, with a name for each and
what it is measured inside. This reads that list and writes to it, so a device is added once and
both show it. Every change reads the list fresh and keeps every device and field it does not
change. Hiding a device is this integration's own setting and never touches the Energy dashboard.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, cast

from homeassistant.components.sensor import SensorDeviceClass, SensorStateClass
from homeassistant.helpers.storage import Store

from .const import (
    CONF_EXPORT_ENERGY,
    CONF_IMPORT_ENERGY,
    DOMAIN,
    METER_TARGETS,
)
from .cost_statistics import statistic_id
from .meter import KWH_PER_UNIT

if TYPE_CHECKING:
    from homeassistant.components.energy.data import EnergyManager
    from homeassistant.core import HomeAssistant

    from .coordinator import TariffCoordinator

_VERSION = 1
_LIST = "device_consumption"
_COUNTING = (SensorStateClass.TOTAL, SensorStateClass.TOTAL_INCREASING)
# What a grid connection's cost can come from: the statistic, or the price it is worked out from.
_COSTS = {
    "import": ("stat_energy_from", "stat_cost", "entity_energy_price", "number_energy_price"),
    "export": (
        "stat_energy_to", "stat_compensation",
        "entity_energy_price_export", "number_energy_price_export",
    ),
}


class UnknownDevice(ValueError):
    """The sensor named cannot be added, or is not in the list."""


class CostsTaken(ValueError):
    """The Energy dashboard already has another cost, and the user has not said to replace it."""


@dataclass(frozen=True)
class Device:
    """One device of the Energy dashboard's list."""

    id: str  # the statistic the energy is read from, which is the sensor's entity id
    name: str
    own_name: str  # the name with none typed
    inside: str | None  # the device it is measured inside
    hidden: bool

    def as_dict(self) -> dict[str, Any]:
        return {
            "id": self.id, "name": self.name, "own_name": self.own_name,
            "inside": self.inside, "hidden": self.hidden,
        }


class DeviceList:
    """Reads and changes the list of devices."""

    def __init__(self, hass: HomeAssistant) -> None:
        self._hass = hass
        self._store: Store[dict[str, Any]] = Store(hass, _VERSION, f"{DOMAIN}.devices")

    async def _manager(self) -> EnergyManager:
        # Imported here so the tariff sensors work in a home without the energy integration.
        from homeassistant.components.energy.data import async_get_manager  # noqa: PLC0415

        return await async_get_manager(self._hass)

    async def _rows(self) -> list[dict[str, Any]]:
        """The Energy dashboard's rows, copied so that nothing changes before it is saved."""
        saved: Any = (await self._manager()).data or {}
        return [dict(row) for row in saved.get(_LIST, [])]

    async def _hidden(self) -> set[str]:
        return set((await self._store.async_load() or {}).get("hidden", []))

    async def devices(self) -> list[Device]:
        hidden = await self._hidden()
        return [
            Device(
                row["stat_consumption"],
                row.get("name") or self._name(row["stat_consumption"]),
                self._name(row["stat_consumption"]),
                row.get("included_in_stat"),
                row["stat_consumption"] in hidden,
            )
            for row in await self._rows()
        ]

    def _name(self, sensor: str) -> str:
        state = self._hass.states.get(sensor)
        return sensor if state is None else state.name

    async def found(self, meters: Sequence[str]) -> list[dict[str, str]]:
        """The sensors that count energy and are not in the list, without the home's *meters*."""
        saved: Any = (await self._manager()).data or {}
        taken = {row["stat_consumption"] for row in saved.get(_LIST, [])} | set(meters)
        for source in saved.get("energy_sources", []):
            taken |= {source.get("stat_energy_from"), source.get("stat_energy_to")}
        found = [
            {"id": state.entity_id, "name": state.name}
            for state in self._hass.states.async_all("sensor")
            if state.entity_id not in taken
            and state.attributes.get("device_class") == SensorDeviceClass.ENERGY
            and state.attributes.get("state_class") in _COUNTING
            and state.attributes.get("unit_of_measurement") in KWH_PER_UNIT
        ]
        return sorted(found, key=lambda row: row["name"].casefold())

    async def add(self, sensor: str, name: str, inside: str | None) -> None:
        rows = await self._rows()
        held = {row["stat_consumption"] for row in rows}
        if sensor in held or self._hass.states.get(sensor) is None:
            raise UnknownDevice(f"{sensor} is already in the list, or is not a sensor here")
        if inside is not None and inside not in held:
            raise UnknownDevice(f"{inside} is not in the list")
        row = {"stat_consumption": sensor}
        if name and name != self._name(sensor):
            row["name"] = name
        if inside is not None:
            row["included_in_stat"] = inside
        await self._save([*rows, row])
        await self.hide(sensor, hidden=False)

    async def rename(self, sensor: str, name: str) -> None:
        """Give a device a name. An empty one, or the sensor's own, goes back to the sensor's."""
        rows = await self._rows()
        row = next((row for row in rows if row["stat_consumption"] == sensor), None)
        if row is None:
            raise UnknownDevice(f"{sensor} is not in the list")
        row.pop("name", None)
        if name and name != self._name(sensor):
            row["name"] = name
        await self._save(rows)

    async def _save(self, rows: list[dict[str, Any]]) -> None:
        await (await self._manager()).async_update(cast(Any, {_LIST: rows}))

    async def hide(self, sensor: str, *, hidden: bool) -> None:
        held = await self._hidden()
        changed = held | {sensor} if hidden else held - {sensor}
        if changed != held:
            await self._store.async_save({"hidden": sorted(changed)})

    async def async_remove(self) -> None:
        await self._store.async_remove()

    async def costs(self, coordinator: TariffCoordinator) -> dict[str, Any] | None:
        """Whether the Energy dashboard's grid costs are this plan's, and what they are if not.

        None when it has no grid connection on the meter this tariff follows.
        """
        saved: Any = (await self._manager()).data or {}
        source = _grid_of(saved.get("energy_sources", []), coordinator)
        if source is None:
            return None
        ours = _ours(source, coordinator)
        now = [
            self._cost_now(source, flow)
            for flow, (_meter, statistic, *_rest) in _COSTS.items()
            if statistic in ours and source.get(statistic) != ours[statistic]
        ]
        return {"ours": not now, "replaces": [cost for cost in now if cost is not None]}

    def _cost_now(self, source: dict[str, Any], flow: str) -> str | None:
        """What a grid connection's cost comes from now, as a person would name it."""
        _meter, statistic, entity, number = _COSTS[flow]
        chosen = source.get(statistic) or source.get(entity)
        if chosen:
            return self._name(chosen)
        price = source.get(number)
        return None if price is None else str(price)

    async def use_our_costs(self, coordinator: TariffCoordinator, *, replace: bool) -> None:
        """Have the Energy dashboard read this plan's cost and compensation statistics."""
        manager = await self._manager()
        saved: Any = manager.data or {}
        sources = [dict(source) for source in saved.get("energy_sources", [])]
        source = _grid_of(sources, coordinator)
        if source is None:
            raise UnknownDevice("The Energy dashboard has no grid connection on this meter")
        if not replace and (await self.costs(coordinator) or {}).get("replaces"):
            raise CostsTaken("The Energy dashboard already has a cost for the grid")
        ours = _ours(source, coordinator)
        for _meter, statistic, entity, number in _COSTS.values():
            if statistic in ours:
                source.update({statistic: ours[statistic], entity: None, number: None})
        await manager.async_update(cast(Any, {"energy_sources": sources}))


def _grid_of(
    sources: Sequence[dict[str, Any]], coordinator: TariffCoordinator
) -> dict[str, Any] | None:
    """The grid connection that reads the meter this tariff follows."""
    meter = coordinator.fuel.options.get(CONF_IMPORT_ENERGY)
    if not meter or coordinator.cost_stats is None:
        return None
    return next(
        (s for s in sources if s.get("type") == "grid" and s.get("stat_energy_from") == meter), None
    )


def _ours(source: dict[str, Any], coordinator: TariffCoordinator) -> dict[str, str]:
    """The statistics to choose for a connection. Selling only where its meter is ours too."""
    key = coordinator.fuel.store_key
    found = {"stat_cost": statistic_id(key, "import")}
    sold = source.get("stat_energy_to")
    if sold and sold == coordinator.fuel.options.get(CONF_EXPORT_ENERGY):
        found["stat_compensation"] = statistic_id(key, "export")
    return found


def meters_of(coordinator: TariffCoordinator) -> list[str]:
    """The home's own meters, which are no device."""
    options = coordinator.fuel.options
    return [options[option] for option in METER_TARGETS if options.get(option)]
