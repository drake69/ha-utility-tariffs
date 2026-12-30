"""The day solar, and the day a battery, are forecast to have paid for themselves."""

from __future__ import annotations

import logging
from datetime import date, timedelta
from typing import Any

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.core import callback
from homeassistant.util import dt as dt_util
from utility_tariffs_lib.tariff import MissingSeries, SlotHistory

from .const import (
    CONF_BATTERY_CHARGE_ENERGY,
    CONF_BATTERY_DISCHARGE_ENERGY,
)
from .coordinator import TariffCoordinator, TariffData
from .entity import TariffEntity
from .payback import (
    BATTERY,
    DAYS_NEEDED,
    SOLAR,
    Equipment,
    Payback,
    YearSaving,
    equipment_of,
    last_year,
    payback,
    year_saving,
)
from .savings import LOOKBACK_DAYS

_LOGGER = logging.getLogger(__name__)
KEYS = {SOLAR: "solar_payback", BATTERY: "battery_payback"}


class PaybackSensor(TariffEntity, SensorEntity):
    """A forecast date. Unknown until a year is recorded with the equipment in place."""

    _attr_device_class = SensorDeviceClass.DATE

    def __init__(self, coordinator: TariffCoordinator, part: str, equipment: Equipment) -> None:
        super().__init__(coordinator, KEYS[part])
        self._attr_translation_key = KEYS[part]
        self._part = part
        self._equipment = equipment

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self._year.ask()

    @callback
    def _handle_coordinator_update(self) -> None:
        self._year.ask()
        super()._handle_coordinator_update()

    @property
    def _year(self) -> _Year:
        return self.coordinator.held("payback", lambda: _Year(self.coordinator))

    def _today(self) -> date:
        return dt_util.now().astimezone(self.coordinator.data.definition.timezone).date()

    def _found(self) -> tuple[Payback, float] | None:
        yearly = self._year.saving
        if yearly is None or self._equipment.installed > last_year(self._today()).first:
            return None
        saving = yearly.solar if self._part == SOLAR else yearly.battery
        return payback(self._equipment, saving, self._today()), float(saving)

    @property
    def native_value(self) -> date | None:
        found = self._found()
        return None if found is None else found[0].day

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        attributes: dict[str, Any] = {
            "forecast": True,
            "cost": float(self._equipment.cost),
            "installed_on": self._equipment.installed.isoformat(),
            "currency": self.coordinator.data.definition.currency,
            **self._recorded(),
        }
        found = self._found()
        if found is None:
            return attributes
        figure, saving = found
        return attributes | {
            "saving_last_365_days": round(saving, 2),
            "years_to_pay_back": figure.years,
            "saved_so_far_estimate": round(float(figure.saved), 2),
            "paid_back_percent": round(float(100 * figure.saved / self._equipment.cost), 1),
        }

    def _recorded(self) -> dict[str, int]:
        """How much of the year is recorded, so an unknown date explains itself."""
        accountant = self.coordinator.accountant
        span = last_year(self._today())
        days = [] if accountant is None else accountant.store.history.between(
            max(span.first, self._equipment.installed), span.through
        )
        return {"days_recorded": len(days), "days_needed": DAYS_NEEDED}


class _Year:
    """The year's saving, shared by the two sensors. It prices a year of half hours, so it is
    worked out once a day and again when the plan is read again, away from the event loop."""

    def __init__(self, coordinator: TariffCoordinator) -> None:
        self._coordinator = coordinator
        self._done: tuple[date, TariffData] | None = None  # the day and the prices worked out for
        self._running = False
        self.saving: YearSaving | None = None

    @callback
    def ask(self) -> None:
        """Work it out if it is out of date and a year is recorded."""
        coordinator = self._coordinator
        accountant, data = coordinator.accountant, coordinator.data
        today = dt_util.now().astimezone(data.definition.timezone).date()
        if accountant is None or self._running or self._is_done(today):
            return
        span = last_year(today)
        held = accountant.store.history
        # A copy, because the recorded history changes every minute. The days before the year hold
        # the charge the battery began it with.
        days = held.between(span.first - timedelta(days=LOOKBACK_DAYS), span.through)
        if sum(day.day >= span.first for day in days) < DAYS_NEEDED:
            return
        self._running = True
        coordinator.fuel.async_create_background_task(
            coordinator.hass,
            self._work_out(SlotHistory.from_days(held.tz, days), data, today),
            "utility_tariffs payback",
        )

    def _is_done(self, today: date) -> bool:
        return (
            self._done is not None
            and self._done[0] == today
            and self._done[1] is self._coordinator.data
        )

    async def _work_out(self, history: SlotHistory, data: TariffData, today: date) -> None:
        coordinator = self._coordinator
        try:
            self.saving = await coordinator.hass.async_add_executor_job(
                year_saving, history, data, coordinator.fuel.options, last_year(today)
            )
        except MissingSeries as err:  # asked again when the published prices are read
            _LOGGER.debug("The payback of %s waits for prices: %s", coordinator.fuel.title, err)
        finally:
            self._running = False
        self._done = (today, data)
        coordinator.async_update_listeners()


def payback_sensors(coordinator: TariffCoordinator) -> list[PaybackSensor]:
    """A sensor for solar and one for the battery, each once its cost and its day are set. The
    battery's part of the saving needs both of its meters."""
    options = coordinator.fuel.options
    parts = [SOLAR]
    if options.get(CONF_BATTERY_DISCHARGE_ENERGY) and options.get(CONF_BATTERY_CHARGE_ENERGY):
        parts.append(BATTERY)
    return [
        PaybackSensor(coordinator, part, equipment)
        for part in parts
        if (equipment := equipment_of(options, part)) is not None
    ]
