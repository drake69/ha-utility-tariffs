"""The actions that state, forget and list hours a supplier announced at another price."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime
from decimal import Decimal
from typing import TYPE_CHECKING, Any

import voluptuous as vol
from homeassistant.core import ServiceCall, ServiceResponse, SupportsResponse
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.util import dt as dt_util
from utility_tariffs_lib.tariff import OneOffPrice

from .const import ALL_SERVICES, DOMAIN, SERVICE_ELECTRICITY
from .price_windows import (
    ENERGY,
    ORDER,
    PriceWindowRefused,
    async_remove_window,
    async_save_window,
    saved_windows,
    window_row,
)

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant

    from .coordinator import TariffCoordinator

    type Finder = Callable[[ServiceCall], TariffCoordinator]

SERVICE_SET = "set_price_window"
SERVICE_REMOVE = "remove_price_window"
SERVICE_GET = "get_price_windows"
ENERGY_PRICE = "price_window_energy_price"

TARGET: dict[Any, Any] = {
    vol.Required("config_entry_id"): cv.string,
    vol.Optional("service", default=SERVICE_ELECTRICITY): vol.In(ALL_SERVICES),
    vol.Optional("utility"): cv.string,
}
SET_SCHEMA: Any = vol.Schema({
    **TARGET,
    vol.Required("start"): cv.datetime,
    vol.Required("end"): cv.datetime,
    vol.Optional("name"): vol.All(cv.string, vol.Strip, vol.Length(min=1, max=60)),
    vol.Exclusive("percent_off", "terms"): vol.All(
        vol.Coerce(float), vol.Range(min=0, max=100)
    ),
    vol.Exclusive("price", "terms"): vol.All(vol.Coerce(float), vol.Range(min=0, max=1000)),
    vol.Optional("covers", default="all"): vol.In(("all", ENERGY)),
})
REMOVE_SCHEMA: Any = vol.Schema({**TARGET, vol.Required("start"): cv.datetime})
GET_SCHEMA: Any = vol.Schema(TARGET)


def _utc(value: datetime) -> datetime:
    """A time typed in Home Assistant's time zone, unless it names its own."""
    if value.tzinfo is None:
        value = value.replace(tzinfo=dt_util.get_default_time_zone())
    return dt_util.as_utc(value)


def _refused(key: str) -> ServiceValidationError:
    return ServiceValidationError(translation_domain=DOMAIN, translation_key=key)


def _window(coordinator: TariffCoordinator, asked: dict[str, Any]) -> OneOffPrice:
    """The window an action states: free, unless it says how much comes off or what a kWh costs."""
    start, end, price = _utc(asked["start"]), _utc(asked["end"]), asked.get("price")
    if end <= start:
        raise _refused(ORDER)
    if price is not None and asked["covers"] == ENERGY:
        raise _refused(ENERGY_PRICE)
    percent = Decimal(str(asked.get("percent_off", 100)))
    free = price is None and percent == Decimal(100)
    usual_name = coordinator.labels.text("free_hours" if free else "special_hours")
    return OneOffPrice(
        start, end, asked.get("name", usual_name), percent,
        None if price is None else Decimal(str(price)), asked["covers"],
    )


def register_price_windows(hass: HomeAssistant, find: Finder) -> None:
    """Add the three actions. *find* gives the tariff an action names."""

    async def set_window(call: ServiceCall) -> ServiceResponse:
        coordinator = find(call)
        window = _window(coordinator, call.data)
        try:
            await async_save_window(coordinator, window)
        except PriceWindowRefused as err:
            raise _refused(err.key) from err
        return window_row(window)

    async def remove_window(call: ServiceCall) -> None:
        try:
            await async_remove_window(find(call), _utc(call.data["start"]))
        except PriceWindowRefused as err:
            raise _refused(err.key) from err

    async def get_windows(call: ServiceCall) -> ServiceResponse:
        coordinator = find(call)
        return {
            "currency": coordinator.data.definition.currency,
            "windows": [window_row(w) for w in saved_windows(coordinator.fuel.options)],
        }

    hass.services.async_register(
        DOMAIN, SERVICE_SET, set_window, schema=SET_SCHEMA,
        supports_response=SupportsResponse.OPTIONAL,
    )
    hass.services.async_register(DOMAIN, SERVICE_REMOVE, remove_window, schema=REMOVE_SCHEMA)
    hass.services.async_register(
        DOMAIN, SERVICE_GET, get_windows, schema=GET_SCHEMA,
        supports_response=SupportsResponse.ONLY,
    )
