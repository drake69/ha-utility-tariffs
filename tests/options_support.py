"""Drive Configure the way a person does: open a page from the menus, fill it, then save."""

from __future__ import annotations

from typing import Any

from homeassistant.core import HomeAssistant

# The menus on the way to each page, after the tariff's own row on the first page.
WAY = {
    "bills": (),
    "meters_gas": (),
    "meters_water": (),
    "meters_heating": (),
    "windows": ("plan_menu",),
    "export": ("plan_menu",),
    "country": ("plan_menu",),
    "manual_edit": ("plan_menu",),
    "meters": ("meters_menu",),
    "battery": ("meters_menu",),
    "payback": ("meters_menu",),
}
SERVICE_OF = {"meters_gas": "gas", "meters_water": "water", "meters_heating": "heating"}


async def open_menu(hass: HomeAssistant, entry_id: str) -> dict[str, Any]:
    result = await hass.config_entries.options.async_init(entry_id)
    assert result["step_id"] == "init"
    return result


async def open_page(
    hass: HomeAssistant, flow_id: str, page: str, service: str = "electricity"
) -> dict[str, Any]:
    """Go from the first page to a page, through the tariff it belongs to."""
    flow = hass.config_entries.options
    steps = (page,)
    if page in WAY:
        steps = (f"tariff_{SERVICE_OF.get(page, service)}", *WAY[page], page)
    for step in steps:
        result = await flow.async_configure(flow_id, {"next_step_id": step})
    return result


async def back_to_menu(hass: HomeAssistant, result: dict[str, Any]) -> dict[str, Any]:
    """Choose Back until the first page shows."""
    flow = hass.config_entries.options
    while result["step_id"] != "init":
        back = "tariff" if "tariff" in result["menu_options"] else "init"
        result = await flow.async_configure(result["flow_id"], {"next_step_id": back})
    return result


async def fill_page(
    hass: HomeAssistant, flow_id: str, page: str, user_input: dict[str, Any],
    service: str = "electricity",
) -> dict[str, Any]:
    """Open one page, submit it and go back. Returns the first page again."""
    result = await open_page(hass, flow_id, page, service)
    assert result["step_id"] == page
    result = await hass.config_entries.options.async_configure(flow_id, user_input)
    assert result["type"] == "menu", result  # saved, and back where the page was opened from
    return await back_to_menu(hass, result)


async def fill_bills(
    hass: HomeAssistant, flow_id: str, service: str, user_input: dict[str, Any]
) -> dict[str, Any]:
    return await fill_page(hass, flow_id, "bills", user_input, service)


async def fill_windows(
    hass: HomeAssistant, flow_id: str, service: str, user_input: dict[str, Any]
) -> dict[str, Any]:
    return await fill_page(hass, flow_id, "windows", user_input, service)


async def configure(
    hass: HomeAssistant, entry_id: str, service: str = "electricity", **pages: dict[str, Any]
) -> dict[str, Any]:
    """Fill each named page, then choose Done. Returns the result of closing."""
    flow = await open_menu(hass, entry_id)
    for page, user_input in pages.items():
        flow = await fill_page(hass, flow["flow_id"], page, user_input, service)
    return await hass.config_entries.options.async_configure(
        flow["flow_id"], {"next_step_id": "done"}
    )
