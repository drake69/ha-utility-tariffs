"""The Energy dashboard's settings, in the form each Home Assistant keeps them."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest
from homeassistant.core import HomeAssistant

from custom_components.utility_tariffs.device_prefs import DeviceList
from custom_components.utility_tariffs.energy_prefs import (
    BATTERY,
    GAS,
    GRID,
    WATER,
    EnergyPrefs,
    is_kind,
)
from custom_components.utility_tariffs.energy_suggest import (
    energy_dashboard_meters,
    one_meter_dashboard_meter,
)

from .support.devices import grid_source, show_sensor

SHOWER = {"resource": "water", "stat_consumption": "sensor.shower"}
FRIDGE = {"resource": "electricity", "stat_consumption": "sensor.fridge"}
SOLAR = {"resource": "electricity", "type": "production", "stat_energy_from": "sensor.solar"}
STORAGE = {
    "resource": "electricity", "type": "storage",
    "stat_energy_from": "sensor.battery_out", "stat_energy_to": "sensor.battery_in",
}


class Manager:
    """The Energy dashboard's manager from 2027.1: it drops an update with an old name."""

    def __init__(self, data: dict[str, Any] | None) -> None:
        self.data = data

    @staticmethod
    def default_preferences() -> dict[str, Any]:
        return {"sources": [], "devices": [], "fixed_costs": []}

    async def async_update(self, update: dict[str, Any]) -> None:
        held = self.data or self.default_preferences()
        self.data = {**held, **{key: update[key] for key in held if key in update}}


def _grid(meter: str, sold: str | None = None) -> dict[str, Any]:
    return {**grid_source(meter, sold), "resource": "electricity", "type": "meter"}


@pytest.fixture
def saved(monkeypatch: pytest.MonkeyPatch) -> Callable[..., Manager]:
    """Give Home Assistant the settings of 2027.1."""

    def give(data: dict[str, Any] | None) -> Manager:
        manager = Manager(data)

        async def found(_hass: HomeAssistant) -> Manager:
            return manager

        monkeypatch.setattr("homeassistant.components.energy.data.async_get_manager", found)
        return manager

    return give


async def test_the_meters_are_suggested_from_the_new_settings(
    hass: HomeAssistant, saved: Callable[..., Manager]
) -> None:
    show_sensor(hass, "sensor.gas", "Gas", unit_of_measurement="m³")
    gas = {"resource": "gas", "type": "meter", "stat_energy_from": "sensor.gas"}
    heat = {"resource": "heat", "type": "meter", "stat_energy_from": "sensor.heat"}
    saved({"sources": [heat, gas, SOLAR, _grid("sensor.in", "sensor.out"), STORAGE], "devices": []})

    assert await energy_dashboard_meters(hass) == {
        "import_energy_entity": "sensor.in",
        "export_energy_entity": "sensor.out",
        "battery_discharge_energy_entity": "sensor.battery_out",
        "battery_charge_energy_entity": "sensor.battery_in",
        "solar_energy_entity": "sensor.solar",
    }
    assert await one_meter_dashboard_meter(hass, "gas") == {"import_energy_entity": "sensor.gas"}
    assert await one_meter_dashboard_meter(hass, "water") == {}


async def test_a_device_is_added_and_the_water_devices_stay(
    hass: HomeAssistant, saved: Callable[..., Manager]
) -> None:
    show_sensor(hass, "sensor.oven", "Oven")
    manager = saved({"sources": [], "devices": [SHOWER, FRIDGE], "fixed_costs": [{"id": "a"}]})
    devices = DeviceList(hass)

    assert [device.id for device in await devices.devices()] == ["sensor.fridge"]
    await devices.add("sensor.oven", "Big oven", "sensor.fridge")

    assert manager.data == {
        "sources": [],
        "devices": [
            FRIDGE,
            {
                "resource": "electricity", "stat_consumption": "sensor.oven", "name": "Big oven",
                "included_in_stat": "sensor.fridge",
            },
            SHOWER,
        ],
        "fixed_costs": [{"id": "a"}],
    }


async def test_the_first_device_of_a_home_with_no_settings_is_kept(
    hass: HomeAssistant, saved: Callable[..., Manager]
) -> None:
    show_sensor(hass, "sensor.oven", "Oven")
    manager = saved(None)

    await DeviceList(hass).add("sensor.oven", "", None)

    assert manager.data is not None
    assert manager.data["devices"] == [{"resource": "electricity", "stat_consumption": "sensor.oven"}]


async def test_a_battery_measured_by_direction_is_no_device(
    hass: HomeAssistant, saved: Callable[..., Manager]
) -> None:
    show_sensor(hass, "sensor.from_solar", "Battery from solar")
    show_sensor(hass, "sensor.to_home", "Battery to home")
    show_sensor(hass, "sensor.oven", "Oven")
    battery = {
        "resource": "electricity", "type": "storage",
        "stat_energy_from_solar": "sensor.from_solar", "stat_energy_to_home": "sensor.to_home",
    }
    saved({"sources": [battery], "devices": []})

    assert [group["name"] for group in await DeviceList(hass).groups([])] == ["Oven"]


async def test_a_source_is_saved_back_in_the_new_form() -> None:
    manager = Manager({"sources": [_grid("sensor.in"), SOLAR], "devices": [SHOWER]})
    prefs = EnergyPrefs(manager)  # type: ignore[arg-type]
    grid, solar = prefs.sources()
    grid["stat_cost"] = "utility_tariffs:cost"
    assert manager.data is not None
    assert manager.data["sources"][0]["stat_cost"] is None  # a copy, until it is saved

    await prefs.save_sources([grid, solar])

    assert manager.data["sources"] == [{**_grid("sensor.in"), "stat_cost": "utility_tariffs:cost"}, SOLAR]
    assert prefs.devices(WATER) == [SHOWER]


@pytest.mark.parametrize(("source", "kind"), [
    ({"type": "grid"}, GRID), ({"type": "battery"}, BATTERY), ({"type": "gas"}, GAS),
    (_grid("sensor.in"), GRID), (STORAGE, BATTERY),
    ({"resource": "water", "type": "meter"}, WATER),
])
def test_a_source_is_one_kind_in_both_forms(source: dict[str, Any], kind: str) -> None:
    assert [one for one in (GRID, BATTERY, GAS, WATER) if is_kind(source, one)] == [kind]
