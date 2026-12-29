"""How far back plans are compared, chosen live from the dashboard."""

from __future__ import annotations

from typing import TYPE_CHECKING

from homeassistant.components.select import SelectEntity
from homeassistant.const import EntityCategory

from .const import COMPARE_BILLS, COMPARE_LONGEST, CONF_COMPARE_BILLS
from .coordinator import TariffConfigEntry, TariffCoordinator
from .entity import TariffEntity, per_fuel

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant
    from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: TariffConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    for coordinator, add in per_fuel(entry, async_add_entities):
        if coordinator.ranker is not None:  # nothing is compared without a meter
            add([CompareBillsSelect(coordinator)])


class CompareBillsSelect(TariffEntity, SelectEntity):
    """The number of whole bills plans are compared over, kept in the entry's options.

    The dashboard and the suggestion of a cheaper plan follow it at once, with no reload. A range
    longer than the history holds falls back to the longest one held.
    """

    _attr_entity_category = EntityCategory.CONFIG
    _attr_translation_key = CONF_COMPARE_BILLS

    def __init__(self, coordinator: TariffCoordinator) -> None:
        super().__init__(coordinator, CONF_COMPARE_BILLS)
        self._attr_options = [COMPARE_LONGEST, *(str(count) for count in COMPARE_BILLS)]

    @property
    def current_option(self) -> str:
        return str(self.coordinator.fuel.options.get(CONF_COMPARE_BILLS, COMPARE_LONGEST))

    async def async_select_option(self, option: str) -> None:
        fuel = self.coordinator.fuel
        fuel.async_update(self.hass, {**fuel.data, CONF_COMPARE_BILLS: option})
        if self.coordinator.ranker is not None:
            self.coordinator.ranker.async_range_changed()
        self.coordinator.async_update_listeners()
