"""The websocket commands behind the "What each device cost" card.

`utility_tariffs/devices` gives the costs over a range and `utility_tariffs/device_runs` the last
times one device ran. `utility_tariffs/devices_list` gives the
list to choose from and `utility_tariffs/devices_change` changes it. Those two are for
administrators only, as they read and write the Energy dashboard's settings.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING, Any

from .board import coordinator_for
from .const import DOMAIN
from .device_book import BILL, RANGES, device_costs, device_runs
from .device_prefs import CostsTaken, DeviceList, UnknownDevice, meters_of

if TYPE_CHECKING:
    from homeassistant.components.websocket_api.connection import ActiveConnection
    from homeassistant.core import HomeAssistant

    from .coordinator import TariffCoordinator

WS_COSTS = f"{DOMAIN}/devices"
WS_RUNS = f"{DOMAIN}/device_runs"
WS_LIST = f"{DOMAIN}/devices_list"
WS_CHANGE = f"{DOMAIN}/devices_change"
MAX_NAME = 80
MAX_RUNS = 5
# `take` and `leave` name a whole device. The rest, except `costs`, name one sensor.
CHANGES = ("take", "leave", "add", "name", "inside", "hide", "show", "costs")


async def list_of(coordinator: TariffCoordinator, devices: DeviceList) -> dict[str, Any]:
    """Everything the page that chooses devices shows."""
    return {
        "groups": await devices.groups(meters_of(coordinator)),
        "costs": await devices.costs(coordinator),
    }


async def change(
    coordinator: TariffCoordinator, devices: DeviceList, asked: Mapping[str, Any]
) -> None:
    """Make the one change asked for."""
    what, sensor = asked["change"], asked.get("device", "")
    name = asked.get("name", "").strip()
    if what == "take":
        await devices.take(sensor, meters_of(coordinator))
    elif what == "leave":
        await devices.leave(sensor, meters_of(coordinator))
    elif what == "inside":
        await devices.put_inside(sensor, asked.get("inside"))
    elif what == "add":
        await devices.add(sensor, name, asked.get("inside"))
    elif what == "name":
        await devices.rename(sensor, name)
    elif what == "costs":
        await devices.use_our_costs(coordinator, replace=asked.get("replace", False))
    else:
        await devices.hide(sensor, hidden=what == "hide")


async def _costs(hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]) -> None:
    if (coordinator := _tariff(hass, connection, msg)) is None:
        return
    devices = await DeviceList(hass).devices()
    asked = (msg["range"], msg.get("end"))
    connection.send_result(msg["id"], {
        "listed": len(devices), "costs": await device_costs(coordinator, devices, asked),
    })


async def _runs(hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]) -> None:
    """The last runs of one device, the latest first."""
    if (coordinator := _tariff(hass, connection, msg)) is None:
        return
    device = msg["device"]
    found = await device_runs(coordinator, await DeviceList(hass).devices(), [device])
    connection.send_result(msg["id"], [
        {
            "start": run.start.isoformat(), "end": run.end.isoformat(),
            "kwh": round(run.kwh, 3), "cost": round(run.cost, 2),
        }
        for run in reversed(found.get(device, [])[-MAX_RUNS:])
    ])


async def _list(hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]) -> None:
    if (coordinator := _tariff(hass, connection, msg)) is not None:
        connection.send_result(msg["id"], await list_of(coordinator, DeviceList(hass)))


async def _change(hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]) -> None:
    if (coordinator := _tariff(hass, connection, msg)) is None:
        return
    devices = DeviceList(hass)
    try:
        await change(coordinator, devices, msg)
    except UnknownDevice as err:
        connection.send_error(msg["id"], "not_found", str(err))
    except CostsTaken as err:
        connection.send_error(msg["id"], "costs_taken", str(err))
    else:
        connection.send_result(msg["id"], await list_of(coordinator, devices))


def _tariff(
    hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]
) -> TariffCoordinator | None:
    found = coordinator_for(hass, msg["key"])
    if found is None:
        connection.send_error(msg["id"], "not_found", "That tariff is not loaded")
    return found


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

    costs: dict[Any, Any] = {
        vol.Required("type"): WS_COSTS, vol.Required("key"): str,
        vol.Optional("range", default=BILL): vol.In(RANGES), vol.Optional("end"): cv.date,
    }
    ran: dict[Any, Any] = {
        vol.Required("type"): WS_RUNS, vol.Required("key"): str, vol.Required("device"): str,
    }
    listed: dict[Any, Any] = {vol.Required("type"): WS_LIST, vol.Required("key"): str}
    changed: dict[Any, Any] = {
        vol.Required("type"): WS_CHANGE, vol.Required("key"): str,
        vol.Required("change"): vol.In(CHANGES),
        vol.Optional("device"): str, vol.Optional("inside"): str, vol.Optional("replace"): bool,
        vol.Optional("name"): vol.All(str, vol.Length(max=MAX_NAME)),
    }
    for command in (
        websocket_command(costs)(async_response(_costs)),
        websocket_command(ran)(async_response(_runs)),
        require_admin(websocket_command(listed)(async_response(_list))),
        require_admin(websocket_command(changed)(async_response(_change))),
    ):
        websocket_api.async_register_command(hass, command)
