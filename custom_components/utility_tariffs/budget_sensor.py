"""The sensor of a budget, made when one is set and removed when it is taken away."""

from __future__ import annotations

from typing import Any

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.core import callback
from homeassistant.helpers import entity_registry as er

from .budget import budget_of, budget_row
from .const import DOMAIN
from .coordinator import TariffCoordinator
from .entity import AddEntities, TariffEntity
from .year_sensor import async_setup_year_sensors

KEY = "budget_left"


class BudgetSensor(TariffEntity, SensorEntity):
    """What is left of the budget once this bill is where it is heading. Below zero is over."""

    _attr_device_class = SensorDeviceClass.MONETARY
    _attr_suggested_display_precision = 2
    _attr_translation_key = KEY

    def __init__(self, coordinator: TariffCoordinator) -> None:
        super().__init__(coordinator, KEY)
        self._attr_native_unit_of_measurement = coordinator.data.definition.currency

    @property
    def native_value(self) -> float | None:
        row = budget_row(self.coordinator)
        return None if row is None else row["left"]

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        row = budget_row(self.coordinator)
        return None if row is None else {k: v for k, v in row.items() if k != "left"}


def async_setup_ahead_sensors(coordinator: TariffCoordinator, add: AddEntities) -> None:
    """Add the sensors of what is still to come: the year ahead and its payment, and what is left
    of a budget for as long as one is set."""
    async_setup_year_sensors(coordinator, add)
    shown = False

    @callback
    def follow() -> None:
        nonlocal shown
        wanted = budget_of(coordinator.fuel.options) is not None
        if wanted and not shown:
            add([BudgetSensor(coordinator)])
        if not wanted:
            registry = er.async_get(coordinator.hass)
            found = registry.async_get_entity_id("sensor", DOMAIN, f"{coordinator.fuel.key}_{KEY}")
            if found is not None:
                registry.async_remove(found)
        shown = wanted

    follow()
    coordinator.fuel.async_on_unload(coordinator.async_add_listener(follow))
