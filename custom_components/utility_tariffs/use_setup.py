"""What a home chose to show with its gas, oil or other heating fuel: the boiler and the tank.

The readings are guessed from the names of the boiler's own entities, and a person can change each
one on the tariff's page. What they chose is this integration's own setting, by the tariff's key.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from typing import TYPE_CHECKING, Any

from homeassistant.helpers import entity_registry
from homeassistant.helpers.storage import Store

from .const import DOMAIN, SERVICE_CUSTOM, SERVICE_GAS, SERVICE_HEATING, SERVICE_WATER
from .device_groups import Grouping
from .device_types import plain

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant, State

    from .coordinator import TariffCoordinator

_VERSION = 1
HEATING, HOT_WATER, FLOW = "heating", "hot_water", "flow"
OUTSIDE, TANK = "outside", "tank"
STORED, CAPACITY = "stored", "capacity"  # hot water kept in a tank, and what the oil tank holds
YES_NO = ("yes", "no")
MAX_CAPACITY = 100_000

WATER_USE, GAS_USE, TANK_USE, HEAT_USE = "water", "gas", "tank", "heat"
# What can be chosen for each kind of tariff, in the order the page asks.
ROLES: dict[str, tuple[str, ...]] = {
    WATER_USE: (),
    GAS_USE: (HEATING, HOT_WATER, STORED, FLOW, OUTSIDE),
    TANK_USE: (TANK, CAPACITY, HEATING, HOT_WATER, STORED, FLOW, OUTSIDE),
    HEAT_USE: (HEATING, HOT_WATER, OUTSIDE),
}
_DOMAINS = ("binary_sensor", "switch", "climate", "sensor", "number")
ENTITY_ROLES = (HEATING, HOT_WATER, FLOW, OUTSIDE, TANK)
TANK_UNITS = {"l": ("L", "m³", "gal", "%"), "kg": ("kg", "%")}

_HEATING_WORDS = ("central heating", "heating", " ch ", "heizung", "chauffage", "calefac",
                  "riscald", "verwarming", "ogrzew", "aquecimento", "opvarmning", "teamh")
_WATER_WORDS = ("hot water", "dhw", "domestic", "warmwasser", "eau chaude", "agua caliente",
                "acqua calda", "warm water", "ciepla woda", "agua quente", "varmt", "uisce te")
_FLOW_WORDS = ("flow temp", "flow set", "supply temp", "vorlauf", "depart", "impulsion", "mandata",
               "aanvoer", "zasilan", "fremlob", "target flow", "control setpoint")
_OUTSIDE_WORDS = ("outside", "outdoor", "aussen", "exterieur", "exterior", "esterna", "buiten",
                  "zewnetrz", "udendors", "lasmuigh")
_TANK_WORDS = (" oil", "kerosene", "heizol", "fioul", "mazout", "gasoleo", "gasolio", "stookolie",
               "olej opal", "fyringsolie", "lpg", "propan", "butan")


def use_of(coordinator: TariffCoordinator) -> str | None:
    """What kind of use a tariff is for, or None when there is nothing to say of it."""
    unit = coordinator.data.definition.unit
    if coordinator.service == SERVICE_WATER:
        return WATER_USE
    if coordinator.service == SERVICE_GAS:
        return GAS_USE
    if coordinator.service == SERVICE_HEATING:
        return HEAT_USE
    if coordinator.service != SERVICE_CUSTOM:
        return None
    return {"m3": WATER_USE, "l": TANK_USE, "kg": TANK_USE, "kWh": HEAT_USE}.get(unit)


class SetupStore:
    """Keeps what was chosen for each tariff."""

    def __init__(self, hass: HomeAssistant) -> None:
        self._store: Store[dict[str, dict[str, Any]]] = Store(hass, _VERSION, f"{DOMAIN}.uses")

    async def of(self, key: str) -> dict[str, Any]:
        return dict((await self._store.async_load() or {}).get(key, {}))

    async def choose(self, key: str, role: str, value: Any) -> None:
        """Keep a choice. An empty one is kept too, so that a guess does not come back."""
        held = await self._store.async_load() or {}
        await self._store.async_save({**held, key: {**held.get(key, {}), role: value}})

    async def async_remove(self) -> None:
        await self._store.async_remove()


class Setup:
    """The entities of one tariff's boiler and tank, chosen or guessed, and what else fits."""

    def __init__(self, hass: HomeAssistant, chosen: Mapping[str, Any], use: str, unit: str) -> None:
        self._homes = Grouping(hass)
        registry = entity_registry.async_get(hass)
        self._states = [
            state for state in hass.states.async_all(_DOMAINS)
            if (row := registry.async_get(state.entity_id)) is None or row.platform != DOMAIN
        ]
        self._chosen, self._unit = chosen, unit
        self.roles = ROLES[use]
        self.now: dict[str, Any] = {**self._guessed(), **{
            role: value for role, value in chosen.items() if role in self.roles
        }}

    def entity(self, role: str) -> str | None:
        return self.now.get(role) or None

    @property
    def stored(self) -> bool | None:
        """Whether the boiler fills a hot water tank. None until someone says."""
        return {"yes": True, "no": False}.get(self.now.get(STORED, ""))

    @property
    def capacity(self) -> float | None:
        return self.now.get(CAPACITY) or None

    def choices(self) -> dict[str, list[dict[str, str]]]:
        """Every entity that can be each reading, by its device's name and its own."""
        return {
            role: sorted(
                ({"id": s.entity_id, "name": self._called(s)} for s in self._fitting(role)),
                key=lambda row: row["name"].casefold(),
            )
            for role in self.roles if role in ENTITY_ROLES
        }

    def _called(self, state: State) -> str:
        home = self._homes.of(state.entity_id).name
        short = self._homes.reading(state.entity_id).short
        return home if home == short else f"{home}: {short}"

    def _fitting(self, role: str) -> list[State]:
        return [state for state in self._states if _fits(role, state, self._unit)]

    def _guessed(self) -> dict[str, str]:
        found = {
            OUTSIDE: _first(self._fitting(OUTSIDE), _OUTSIDE_WORDS),
            TANK: _first(self._fitting(TANK), _TANK_WORDS),
            **self._boiler(),
        }
        return {role: entity for role, entity in found.items() if entity and role in self.roles}

    def _boiler(self) -> dict[str, str | None]:
        """The readings of a device that tells heating and hot water apart, as a boiler does."""
        homes: dict[str, list[State]] = defaultdict(list)
        for state in (*self._fitting(HOT_WATER), *self._fitting(FLOW)):
            homes[self._homes.of(state.entity_id).id].append(state)
        for beside in homes.values():
            says = [state for state in beside if state.domain == "binary_sensor"]
            water = _first(says, _WATER_WORDS)
            heating = _first((s for s in says if s.entity_id != water), _HEATING_WORDS)
            if water and heating:
                flows = [state for state in beside if state.domain != "binary_sensor"]
                return {HEATING: heating, HOT_WATER: water, FLOW: _first(flows, _FLOW_WORDS)}
        return {}


def _first(states: Iterable[State], words: Sequence[str]) -> str | None:
    return next((
        state.entity_id for state in states
        if any(word in plain(f"{state.name} {state.entity_id.partition('.')[2]}")
               for word in words)
    ), None)


def _fits(role: str, state: State, unit: str) -> bool:
    """Whether the entity can be shown as *role* at all."""
    kind, measured = (state.attributes.get(k) for k in ("device_class", "unit_of_measurement"))
    if role in (HEATING, HOT_WATER):
        return state.domain in ("binary_sensor", "switch") or (
            role == HEATING and state.domain == "climate"
        )
    if role == FLOW:
        return state.domain in ("sensor", "number") and measured in ("°C", "°F")
    if role == OUTSIDE:
        return state.domain == "sensor" and kind == "temperature"
    return state.domain == "sensor" and measured in TANK_UNITS.get(unit, ()) \
        and kind not in ("battery", "humidity", "moisture", "power_factor")
