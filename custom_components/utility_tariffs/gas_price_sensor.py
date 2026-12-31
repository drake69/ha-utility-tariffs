"""The gas price for a cubic metre, on a plan priced per kWh."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from homeassistant.components.sensor import SensorEntity, SensorStateClass
from homeassistant.util import dt as dt_util

from .const import CONF_KWH_PER_M3, SERVICE_GAS
from .coordinator import TariffCoordinator
from .entity import TariffEntity
from .gas_energy import gas_energy
from .priced import import_price_now
from .units import shown_unit

KEY = "import_price_per_m3"


def gas_price_sensors(coordinator: TariffCoordinator) -> list[GasVolumePriceSensor]:
    """The sensor, where the energy in a cubic metre is known. A plan priced per cubic metre
    already shows this as its price."""
    if (
        coordinator.service != SERVICE_GAS
        or coordinator.data.definition.unit != "kWh"
        or gas_energy(coordinator.fuel.options) is None
    ):
        return []
    return [GasVolumePriceSensor(coordinator)]


class GasVolumePriceSensor(TariffEntity, SensorEntity):
    """The price in force for a kWh, times the kWh in a cubic metre of gas today."""

    _attr_translation_key = "gas_price_per_m3"
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_suggested_display_precision = 4

    def __init__(self, coordinator: TariffCoordinator) -> None:
        super().__init__(coordinator, KEY)
        currency = coordinator.data.definition.currency
        self._attr_native_unit_of_measurement = f"{currency}/{shown_unit('m3')}"

    @property
    def native_value(self) -> float | None:
        price, energy = self._price_per_kwh(), self._kwh_per_m3()
        if price is None or energy is None:
            return None
        return float(price * Decimal(str(energy)))

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {CONF_KWH_PER_M3: self._kwh_per_m3()}

    def _price_per_kwh(self) -> Decimal | None:
        stepped = import_price_now(self.coordinator)  # the step the bill period has reached
        if stepped is not None:
            return stepped
        slot = self.coordinator.data.slot_at(dt_util.now())
        return None if slot is None else slot.import_price

    def _kwh_per_m3(self) -> float | None:
        energy = gas_energy(self.coordinator.fuel.options)
        return None if energy is None else energy.on(dt_util.now().date())
