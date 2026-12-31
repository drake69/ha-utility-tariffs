"""Whether the cheapest or the dearest window is under way now."""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING, Any

from homeassistant.components.binary_sensor import BinarySensorEntity
from homeassistant.core import callback
from homeassistant.util import dt as dt_util

from .const import CONF_WINDOW_MINUTES, DEFAULT_WINDOW_MINUTES, SERVICE_ELECTRICITY
from .coordinator import TariffConfigEntry, TariffCoordinator
from .entity import AddEntities, TariffEntity, per_fuel
from .forecast import is_spike, percents_of
from .info_sensor import info_binary_sensors
from .off_peak import around, off_peak_stretches
from .peak_sensor import add_peak_entities
from .price_figures import export_moves
from .price_windows import around as windows_around
from .price_windows import saved_windows, window_row
from .solar_forecast import solar_of
from .solar_sensor import NONE, level_of, outlook_of
from .windows import best_export_window, current_window

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant
    from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
    from utility_tariffs_lib.tariff import OneOffPrice, Window

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: TariffConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    for data, add in per_fuel(entry, async_add_entities):
        add(
            [
                CheapestWindowActive(data, "cheapest_window_active"),
                DearestWindowActive(data, "dearest_window_active"),
                OffPeak(data, "off_peak"),
            ]
        )
        if data.service == SERVICE_ELECTRICITY:  # nothing else is sold
            add([BestExportActive(data)])
            if data.accountant is not None:
                async_setup_solar_active(data, add)
        async_setup_price_window(data, add)
        add(info_binary_sensors(data))
        add_peak_entities(data, add, "binary_sensor")
        if data.data.on_a_feed:  # only a published price can fall below zero
            add([NegativePrice(data, "negative_price"), PriceSpike(data, "price_spike")])


class _WindowActive(TariffEntity, BinarySensorEntity):
    """On while the current window is under way. A window already begun counts as current."""

    _highest = False

    @property
    def is_on(self) -> bool | None:
        minutes = self.coordinator.fuel.options.get(
            CONF_WINDOW_MINUTES, DEFAULT_WINDOW_MINUTES
        )
        now = dt_util.now()
        window = current_window(self.coordinator.data, now, minutes, highest=self._highest)
        return None if window is None else window.start <= now < window.end


class CheapestWindowActive(_WindowActive):
    """On while the current cheapest window is under way."""

    _attr_translation_key = "cheapest_window_active"


class DearestWindowActive(_WindowActive):
    """On while the current dearest window is under way."""

    _attr_translation_key = "dearest_window_active"
    _highest = True


class BestExportActive(TariffEntity, BinarySensorEntity):
    """On while the time that pays most for what is sold is under way.

    Unavailable while every price ahead is the same, because then no time is better."""

    _attr_translation_key = "best_export_active"

    def __init__(self, coordinator: TariffCoordinator) -> None:
        super().__init__(coordinator, "best_export_active")
        self._attr_entity_registry_enabled_default = export_moves(coordinator.data)

    def _window(self) -> Window | None:
        minutes = self.coordinator.fuel.options.get(CONF_WINDOW_MINUTES, DEFAULT_WINDOW_MINUTES)
        return best_export_window(self.coordinator.data, dt_util.now(), minutes)

    @property
    def available(self) -> bool:
        return super().available and self._window() is not None

    @property
    def is_on(self) -> bool | None:
        window = self._window()
        return None if window is None else window.start <= dt_util.now() < window.end


class SolarSurplusActive(TariffEntity, BinarySensorEntity):
    """On in a half hour that is expected to have solar energy to spare."""

    _attr_translation_key = "solar_surplus_active"

    def __init__(self, coordinator: TariffCoordinator) -> None:
        super().__init__(coordinator, "solar_surplus_active")

    @property
    def is_on(self) -> bool | None:
        outlook = outlook_of(self.coordinator)
        return None if outlook is None else level_of(outlook) != NONE


def async_setup_solar_active(coordinator: TariffCoordinator, add: AddEntities) -> None:
    solar_of(coordinator).async_when_found(lambda: add([SolarSurplusActive(coordinator)]))


class OffPeak(TariffEntity, BinarySensorEntity):
    """On while the tariff's lowest import price is in force.

    Unavailable for a tariff with one price all day, or one that follows a price feed, because
    neither has an off-peak period.
    """

    _attr_translation_key = "off_peak"

    def _around(self) -> tuple[datetime | None, datetime | None, datetime | None, datetime | None]:
        data = self.coordinator.data
        stretches = None if data.on_a_feed else off_peak_stretches(data.slots)
        if stretches is None:
            return (None, None, None, None)
        current, upcoming = around(stretches, dt_util.now())
        return (
            current.start if current else None,
            current.end if current else None,
            upcoming.start if upcoming else None,
            upcoming.end if upcoming else None,
        )

    @property
    def available(self) -> bool:
        data = self.coordinator.data
        has_off_peak = not data.on_a_feed and off_peak_stretches(data.slots) is not None
        return super().available and has_off_peak

    @property
    def is_on(self) -> bool:
        return self._around()[0] is not None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        keys = ("current_start", "current_end", "next_start", "next_end")
        return {
            key: moment.isoformat() if moment else None
            for key, moment in zip(keys, self._around(), strict=True)
        }


class PriceWindowActive(TariffEntity, BinarySensorEntity):
    """On during hours a supplier announced at another price. It is there once one was stated."""

    _attr_translation_key = "price_window_active"

    def __init__(self, coordinator: TariffCoordinator) -> None:
        super().__init__(coordinator, "price_window_active")

    def _around(self) -> tuple[OneOffPrice | None, OneOffPrice | None]:
        return windows_around(saved_windows(self.coordinator.fuel.options), dt_util.utcnow())

    @property
    def is_on(self) -> bool:
        return self._around()[0] is not None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """The window under way and the one that follows, each as the actions show it."""
        current, upcoming = self._around()
        return {
            "current": None if current is None else window_row(current),
            "next": None if upcoming is None else window_row(upcoming),
        }


def async_setup_price_window(coordinator: TariffCoordinator, add: AddEntities) -> None:
    """Add the entity now, or when the first window is stated."""
    added = False

    @callback
    def look() -> None:
        nonlocal added
        if not added and saved_windows(coordinator.fuel.options):
            added = True
            add([PriceWindowActive(coordinator)])

    look()
    coordinator.fuel.async_on_unload(coordinator.async_add_listener(look))


class NegativePrice(TariffEntity, BinarySensorEntity):
    """On while the import price in force is below zero, so a load can be run to be paid for it.

    Unavailable when no price is held for now, never off by guess.
    """

    _attr_translation_key = "negative_price"

    @property
    def available(self) -> bool:
        return super().available and self.coordinator.data.slot_at(dt_util.now()) is not None

    @property
    def is_on(self) -> bool | None:
        slot = self.coordinator.data.slot_at(dt_util.now())
        return None if slot is None else slot.import_price < 0


class PriceSpike(TariffEntity, BinarySensorEntity):
    """On while the price is high and at least twice the middle price it is rated against.

    A price level of high is common (one hour in ten by default). A spike is the rare case where
    the price has run away from its normal level, so a load can be stopped. Unavailable when no
    price is held for now or too little is known to rate it, never off by guess.
    """

    _attr_translation_key = "price_spike"

    def _spike(self) -> bool | None:
        data = self.coordinator.data
        return is_spike(data, dt_util.now(), percents_of(self.coordinator.fuel.options))

    @property
    def available(self) -> bool:
        return super().available and self._spike() is not None

    @property
    def is_on(self) -> bool | None:
        return self._spike()
