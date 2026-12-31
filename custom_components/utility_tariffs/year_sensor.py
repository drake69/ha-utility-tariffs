"""Sensors for the year ahead and for the account of a fixed monthly payment.

The forecast is off until someone turns it on, as it prices years of half hours each day. The two
of the payment are made when a payment is set and removed when it is taken away.
"""

from __future__ import annotations

from typing import Any

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.core import callback
from homeassistant.helpers import entity_registry as er

from .const import CONF_PAYMENT, DOMAIN
from .coordinator import TariffCoordinator
from .entity import AddEntities, TariffEntity
from .year_ahead import YearAhead, year_of
from .year_commands import account_row, forecast_row

YEAR = "year_forecast"
BALANCE = "payment_balance"
SUGGESTED = "suggested_payment"
PAYMENT_KEYS = (BALANCE, SUGGESTED)


class YearSensor(TariffEntity, SensorEntity):
    """The likely cost of the next twelve months."""

    _attr_device_class = SensorDeviceClass.MONETARY
    _attr_suggested_display_precision = 2
    _attr_entity_registry_enabled_default = False

    def __init__(self, coordinator: TariffCoordinator, key: str = YEAR) -> None:
        super().__init__(coordinator, key)
        self._attr_translation_key = key
        self._attr_native_unit_of_measurement = coordinator.data.definition.currency

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        year_of(self.coordinator).async_ask()

    @callback
    def _handle_coordinator_update(self) -> None:
        year_of(self.coordinator).async_ask()
        super()._handle_coordinator_update()

    @property
    def _year(self) -> YearAhead | None:
        return year_of(self.coordinator).found

    def _row(self) -> dict[str, Any] | None:
        return None if self._year is None else forecast_row(self._year)

    @property
    def native_value(self) -> float | None:
        row = self._row()
        return None if row is None else row["likely"]

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        row = self._row()
        if row is None:
            return None
        return {"forecast": True, **{key: value for key, value in row.items() if key != "likely"}}


class PaymentSensor(YearSensor):
    """The balance of the account, or the monthly amount that would bring it to nothing."""

    _attr_entity_registry_enabled_default = True

    def _row(self) -> dict[str, Any] | None:
        return None if self._year is None else account_row(self._year)

    @property
    def native_value(self) -> float | None:
        row = self._row()
        if row is None:
            return None
        amount: float = row["balance" if self.translation_key == BALANCE else "suggested"]
        return amount

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        row, account = self._row(), None if self._year is None else self._year.account
        if row is None or account is None:
            return None
        if self.translation_key == SUGGESTED:
            return {
                "current_payment": float(account.plan.instalments[-1].amount),
                "verdict": row["verdict"], "for_next_year": row["settling"],
            }
        then = row["at_settlement"]
        return {
            "counted_from": account.plan.opened.isoformat(),
            "settles_on": account.plan.settles.isoformat(),
            "expected_at_settlement": then["likely"],
            "expected_low": then["low"], "expected_high": then["high"],
            "paid": row["paid"], "spent": row["spent"], "share_recorded": row["recorded"],
        }


def async_setup_year_sensors(coordinator: TariffCoordinator, add: AddEntities) -> None:
    """Add the forecast, and the sensors of the payment for as long as one is set."""
    add([YearSensor(coordinator)])
    shown = False

    @callback
    def follow() -> None:
        nonlocal shown
        wanted = bool(coordinator.fuel.options.get(CONF_PAYMENT))
        if wanted and not shown:
            add([PaymentSensor(coordinator, key) for key in PAYMENT_KEYS])
        if not wanted:
            _remove(coordinator)
        shown = wanted

    follow()
    coordinator.fuel.async_on_unload(coordinator.async_add_listener(follow))


def _remove(coordinator: TariffCoordinator) -> None:
    registry = er.async_get(coordinator.hass)
    for key in PAYMENT_KEYS:
        found = registry.async_get_entity_id("sensor", DOMAIN, f"{coordinator.fuel.key}_{key}")
        if found is not None:
            registry.async_remove(found)
