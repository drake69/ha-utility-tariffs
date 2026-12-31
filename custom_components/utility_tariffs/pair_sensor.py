"""The network plan and the supply plan of a home on two plans, each with its own time of day.

The other price sensors hold the two plans added, which is what a kWh costs. A home that wants to
know which of the two is cheap now, such as a night rate of the network under a supplier's flat
price, reads it here. They exist only for a home that follows two plans.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING, Any

from homeassistant.components.sensor import SensorEntity, SensorEntityDescription
from homeassistant.util import dt as dt_util

from .entity import TariffEntity
from .price_windows import usual
from .units import price_unit

if TYPE_CHECKING:
    from utility_tariffs_lib.tariff import PriceSlot

    from .coordinator import TariffCoordinator, TariffData


def _network(data: TariffData) -> Sequence[PriceSlot]:
    return data.network_slots


def _supply(data: TariffData) -> Sequence[PriceSlot]:
    return () if data.pair is None else data.pair.slots


@dataclass(frozen=True, kw_only=True)
class PairSensorDescription(SensorEntityDescription):
    """One plan of the pair, and what to show of it: the name of its band or its price."""

    slots: Callable[[TariffData], Sequence[PriceSlot]]
    price: bool = False


PAIR_SENSORS = (
    PairSensorDescription(
        key="network_band", translation_key="network_band", slots=_network
    ),
    PairSensorDescription(
        key="supply_band", translation_key="supply_band", slots=_supply
    ),
    PairSensorDescription(
        key="network_import_price", translation_key="network_import_price", slots=_network,
        price=True, suggested_display_precision=4,
    ),
    PairSensorDescription(
        key="supply_import_price", translation_key="supply_import_price", slots=_supply,
        price=True, suggested_display_precision=4,
    ),
)
PAIR_KEYS = tuple(description.key for description in PAIR_SENSORS)


class PairSensor(TariffEntity, SensorEntity):
    """The band or the import price of one of the two plans, in force now."""

    entity_description: PairSensorDescription

    def __init__(self, coordinator: TariffCoordinator, description: PairSensorDescription) -> None:
        super().__init__(coordinator, description.key)
        self.entity_description = description
        if description.price:
            self._attr_native_unit_of_measurement = price_unit(coordinator.data.definition)

    def _now(self) -> tuple[PriceSlot | None, PriceSlot | None]:
        """The slot in force, and the next one with another band or price."""
        slots, now = self.entity_description.slots(self.coordinator.data), dt_util.now()
        current = next((slot for slot in slots if slot.start <= now < slot.end), None)
        return current, next((s for s in slots if s.start > now and _differs(s, current)), None)

    @property
    def native_value(self) -> str | float | None:
        current, _ = self._now()
        if current is None:
            return None
        return float(current.import_price) if self.entity_description.price else current.import_band

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """What changes next, and whether this is the plan's cheapest price of the days held."""
        current, following = self._now()
        if current is None:
            return None
        slots = self.entity_description.slots(self.coordinator.data)
        lowest = min((s.import_price for s in usual(slots)), default=current.import_price)
        return {
            "cheapest": current.import_price <= lowest,
            "next_start": _iso(following.start if following else None),
            "next_band": following.import_band if following else None,
            "next_price": float(following.import_price) if following else None,
        }


def _iso(moment: datetime | None) -> str | None:
    return None if moment is None else moment.isoformat()


def _differs(slot: PriceSlot, current: PriceSlot | None) -> bool:
    return current is None or (slot.import_band, slot.import_price) != (
        current.import_band, current.import_price
    )


def pair_sensors(coordinator: TariffCoordinator) -> list[PairSensor]:
    """The four of a home on two plans, else none."""
    if not coordinator.data.paired:
        return []
    return [PairSensor(coordinator, description) for description in PAIR_SENSORS]
