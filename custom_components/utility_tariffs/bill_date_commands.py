"""The websocket commands behind the "Your bill dates" card.

`utility_tariffs/bill_end_preview` says what a bill would be with another last day, and saves
nothing. `utility_tariffs/bill_end_save` saves the last day, and `utility_tariffs/bill_end_remove`
goes back to the estimate. All three are for administrators only, as they are about the settings.
"""

from __future__ import annotations

from decimal import Decimal
from typing import TYPE_CHECKING, Any

from .bill_ends import (
    BillEnd,
    BillEndRefused,
    async_preview_end,
    async_remove_end,
    async_save_end,
)
from .board import coordinator_for
from .const import DOMAIN

if TYPE_CHECKING:
    from homeassistant.components.websocket_api.connection import ActiveConnection
    from homeassistant.core import HomeAssistant

WS_PREVIEW = f"{DOMAIN}/bill_end_preview"
WS_SAVE = f"{DOMAIN}/bill_end_save"
WS_REMOVE = f"{DOMAIN}/bill_end_remove"
MAX_AMOUNT = 10_000_000


async def _answer(hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]) -> None:
    coordinator = coordinator_for(hass, msg["key"])
    if coordinator is None or coordinator.accountant is None:
        connection.send_error(msg["id"], "not_found", "That tariff is not loaded")
        return
    try:
        if msg["type"] == WS_REMOVE:
            await async_remove_end(coordinator, msg["last_day"])
            found: dict[str, Any] = {}
        else:
            amount = msg.get("amount")
            end = BillEnd(msg["last_day"], None if amount is None else Decimal(str(amount)))
            work = async_save_end if msg["type"] == WS_SAVE else async_preview_end
            found = await work(coordinator, end, msg["replaces"])
    except BillEndRefused as err:
        connection.send_error(msg["id"], err.key, str(err))
        return
    connection.send_result(msg["id"], found)


def register_commands(hass: HomeAssistant) -> None:
    """Add the websocket commands the card asks."""
    import voluptuous as vol  # noqa: PLC0415
    from homeassistant.components import websocket_api  # noqa: PLC0415
    from homeassistant.components.websocket_api.decorators import (  # noqa: PLC0415
        async_response,
        require_admin,
        websocket_command,
    )
    from homeassistant.helpers import config_validation as cv  # noqa: PLC0415

    asked: dict[Any, Any] = {vol.Required("key"): str, vol.Required("last_day"): cv.date}
    amount = vol.All(vol.Any(int, float), vol.Range(min=-MAX_AMOUNT, max=MAX_AMOUNT))
    given = {**asked, vol.Required("replaces"): cv.date, vol.Optional("amount"): amount}
    for command, fields in ((WS_PREVIEW, given), (WS_SAVE, given), (WS_REMOVE, asked)):
        schema = {vol.Required("type"): command, **fields}
        websocket_api.async_register_command(
            hass, require_admin(websocket_command(schema)(async_response(_answer)))
        )
