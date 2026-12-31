"""The websocket command behind the budget card. `utility_tariffs/budget_save` keeps the budget of
a tariff, or forgets it when the amount is None. It is for administrators only."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from .board import coordinator_for
from .budget import budget_row
from .const import CONF_BUDGET, DOMAIN

if TYPE_CHECKING:
    from homeassistant.components.websocket_api.connection import ActiveConnection
    from homeassistant.core import HomeAssistant

WS_SAVE = f"{DOMAIN}/budget_save"
MAX_AMOUNT = 1_000_000


async def _save(hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]) -> None:
    coordinator = coordinator_for(hass, msg["key"])
    if coordinator is None or coordinator.accountant is None:
        connection.send_error(msg["id"], "not_found", "That tariff is not loaded")
        return
    options = {k: v for k, v in coordinator.fuel.options.items() if k != CONF_BUDGET}
    if msg["amount"] is not None:
        options[CONF_BUDGET] = round(float(msg["amount"]), 2)
    coordinator.fuel.async_update(hass, options)
    coordinator.async_update_listeners()
    connection.send_result(msg["id"], {"budget": budget_row(coordinator)})


def register_commands(hass: HomeAssistant) -> None:
    """Add the websocket command the card asks."""
    import voluptuous as vol  # noqa: PLC0415
    from homeassistant.components import websocket_api  # noqa: PLC0415
    from homeassistant.components.websocket_api.decorators import (  # noqa: PLC0415
        async_response,
        require_admin,
        websocket_command,
    )

    amount = vol.Any(
        None, vol.All(vol.Any(int, float), vol.Range(min=0, min_included=False, max=MAX_AMOUNT))
    )
    schema: dict[Any, Any] = {
        vol.Required("type"): WS_SAVE, vol.Required("key"): str, vol.Required("amount"): amount,
    }
    command = websocket_command(schema)(async_response(_save))
    websocket_api.async_register_command(hass, require_admin(command))
