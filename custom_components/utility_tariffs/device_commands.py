"""The websocket commands behind the "What each device cost" card.

`utility_tariffs/devices` gives the costs over a range with what is shown beside each device,
`utility_tariffs/device_more` what one device did in the last days with its advice, and
`utility_tariffs/device_ways` the biggest saving of each device. `utility_tariffs/device_runs` is
what a page with the script of 1.12.0b3 asks. `utility_tariffs/devices_list` gives the list to
choose from and `utility_tariffs/devices_change` changes it. Those two are for administrators only,
as they read and write the Energy dashboard's settings.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING, Any

from .board import coordinator_for
from .const import DOMAIN
from .device_book import BILL, RANGES, device_costs, device_runs
from .device_diary import more_of, shown_with, ways_of
from .device_looks import Looks
from .device_prefs import CostsTaken, DeviceList, UnknownDevice, meters_of
from .device_types import KINDS, ROLES, Timing

if TYPE_CHECKING:
    from homeassistant.components.websocket_api.connection import ActiveConnection
    from homeassistant.core import HomeAssistant

    from .coordinator import TariffCoordinator

WS_COSTS = f"{DOMAIN}/devices"
WS_RUNS = f"{DOMAIN}/device_runs"
WS_MORE = f"{DOMAIN}/device_more"
WS_WAYS = f"{DOMAIN}/device_ways"
WS_LIST = f"{DOMAIN}/devices_list"
WS_CHANGE = f"{DOMAIN}/devices_change"
MAX_NAME = 80
MAX_RUNS = 5
# `take` and `leave` name a whole device. The rest, except `costs`, name one sensor.
CHANGES = (
    "take", "leave", "add", "name", "inside", "hide", "show", "costs",
    "kind", "reading", "car", "awake",
)


async def list_of(coordinator: TariffCoordinator, devices: DeviceList) -> dict[str, Any]:
    """Everything the page that chooses devices shows."""
    groups = await devices.groups(meters_of(coordinator))
    looks = Looks(coordinator.hass, await devices.looks())
    for group in groups:
        for sensor in group["sensors"]:
            sensor["look"] = looks.of(sensor["id"], sensor["name"]).as_dict()
    return {
        "groups": groups, "costs": await devices.costs(coordinator),
        "kinds": {
            name: {"icon": kind.icon, "roles": kind.roles, "awake": kind.timing is Timing.AWAKE}
            for name, kind in KINDS.items()
        },
        "choices": looks.choices(), "cars": looks.cars_here(),
    }


async def _change_look(devices: DeviceList, what: str, asked: Mapping[str, Any]) -> None:
    """Keep what is shown with a device. The Energy dashboard has no place for it."""
    sensor = asked.get("device", "")
    if what == "kind":
        await devices.look(sensor, kind=asked["kind"])
    elif what == "reading":
        await devices.look(sensor, **{asked["role"]: asked.get("entity", "")})
    elif what == "car":
        await devices.car(sensor, asked["entity"], here=asked.get("here", True))
    else:
        await devices.look(sensor, awake=list(asked["awake"]))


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
    elif what in ("kind", "reading", "car", "awake"):
        await _change_look(devices, what, asked)
    elif what == "costs":
        await devices.use_our_costs(coordinator, replace=asked.get("replace", False))
    else:
        await devices.hide(sensor, hidden=what == "hide")


async def _costs(hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]) -> None:
    if (coordinator := _tariff(hass, connection, msg)) is None:
        return
    devices = await DeviceList(hass).devices()
    asked, shown = (msg["range"], msg.get("end")), await shown_with(coordinator, devices)
    fleets = {device: look.cars for device, look in shown.items() if look.cars}
    costs = await device_costs(coordinator, devices, asked, fleets)
    for row in costs["devices"] if costs else []:
        row["look"] = shown[row["id"]].as_dict()
    connection.send_result(msg["id"], {"listed": len(devices), "costs": costs})


async def _more(hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]) -> None:
    if (coordinator := _tariff(hass, connection, msg)) is not None:
        devices = await DeviceList(hass).devices()
        connection.send_result(msg["id"], await more_of(coordinator, devices, msg["device"]))


async def _ways(hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]) -> None:
    if (coordinator := _tariff(hass, connection, msg)) is not None:
        devices = await DeviceList(hass).devices()
        connection.send_result(msg["id"], await ways_of(coordinator, devices))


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
    more = {**ran, vol.Required("type"): WS_MORE}
    ways: dict[Any, Any] = {vol.Required("type"): WS_WAYS, vol.Required("key"): str}
    clock = vol.All(str, vol.Match(r"^([01]\d|2[0-3]):[0-5]\d$"))
    listed: dict[Any, Any] = {vol.Required("type"): WS_LIST, vol.Required("key"): str}
    changed: dict[Any, Any] = {
        vol.Required("type"): WS_CHANGE, vol.Required("key"): str,
        vol.Required("change"): vol.In(CHANGES),
        vol.Optional("device"): str, vol.Optional("inside"): str, vol.Optional("replace"): bool,
        vol.Optional("name"): vol.All(str, vol.Length(max=MAX_NAME)),
        vol.Optional("kind"): vol.In(KINDS), vol.Optional("role"): vol.In(ROLES),
        vol.Optional("entity"): str, vol.Optional("here"): bool,
        vol.Optional("awake"): vol.ExactSequence([clock, clock]),
    }
    for command in (
        websocket_command(costs)(async_response(_costs)),
        websocket_command(ran)(async_response(_runs)),
        websocket_command(more)(async_response(_more)),
        websocket_command(ways)(async_response(_ways)),
        require_admin(websocket_command(listed)(async_response(_list))),
        require_admin(websocket_command(changed)(async_response(_change))),
    ):
        websocket_api.async_register_command(hass, command)
