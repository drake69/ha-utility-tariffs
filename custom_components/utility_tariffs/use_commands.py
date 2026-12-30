"""The websocket commands behind what a home's water, gas or oil went on.

`utility_tariffs/uses` gives the uses, the tank and the advice of one tariff. `uses_choices` gives
what each reading of the boiler or the tank can be taken from, and `uses_change` keeps a choice.
Those two are for administrators only.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from .board import coordinator_for
from .const import DOMAIN
from .use_diary import uses_of
from .use_setup import (
    CAPACITY,
    ENTITY_ROLES,
    MAX_CAPACITY,
    STORED,
    YES_NO,
    Setup,
    SetupStore,
    use_of,
)

if TYPE_CHECKING:
    from homeassistant.components.websocket_api.connection import ActiveConnection
    from homeassistant.core import HomeAssistant

WS_USES = f"{DOMAIN}/uses"
WS_CHOICES = f"{DOMAIN}/uses_choices"
WS_CHANGE = f"{DOMAIN}/uses_change"


async def _uses(hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]) -> None:
    if (coordinator := coordinator_for(hass, msg["key"])) is None:
        connection.send_error(msg["id"], "not_found", "That tariff is not loaded")
        return
    connection.send_result(msg["id"], await uses_of(coordinator))


async def _choices(hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]) -> None:
    coordinator = coordinator_for(hass, msg["key"])
    use = None if coordinator is None else use_of(coordinator)
    if coordinator is None or use is None:
        connection.send_error(msg["id"], "not_found", "That tariff has nothing to choose")
        return
    chosen = await SetupStore(hass).of(msg["key"])
    setup = Setup(hass, chosen, use, coordinator.data.definition.unit)
    connection.send_result(msg["id"], setup.choices())


async def _change(hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]) -> None:
    if (coordinator := coordinator_for(hass, msg["key"])) is None:
        connection.send_error(msg["id"], "not_found", "That tariff is not loaded")
        return
    role = msg["role"]
    value = msg.get({STORED: "stored", CAPACITY: "capacity"}.get(role, "entity"))
    await SetupStore(hass).choose(msg["key"], role, value)
    connection.send_result(msg["id"], await uses_of(coordinator))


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

    uses: dict[Any, Any] = {vol.Required("type"): WS_USES, vol.Required("key"): str}
    choices: dict[Any, Any] = {**uses, vol.Required("type"): WS_CHOICES}
    changed: dict[Any, Any] = {
        vol.Required("type"): WS_CHANGE, vol.Required("key"): str,
        vol.Required("role"): vol.In((*ENTITY_ROLES, STORED, CAPACITY)),
        vol.Optional("entity"): cv.entity_id, vol.Optional("stored"): vol.In(YES_NO),
        vol.Optional("capacity"): vol.All(
            vol.Coerce(float), vol.Range(min=0, min_included=False, max=MAX_CAPACITY)
        ),
    }
    for command in (
        websocket_command(uses)(async_response(_uses)),
        require_admin(websocket_command(choices)(async_response(_choices))),
        require_admin(websocket_command(changed)(async_response(_change))),
    ):
        websocket_api.async_register_command(hass, command)
