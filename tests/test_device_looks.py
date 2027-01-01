"""What is shown with each device: its kind, its other readings, its cars and its advice."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.components.energy.data import async_get_manager
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant, ServiceCall, SupportsResponse
from homeassistant.exceptions import HomeAssistantError
from utility_tariffs_lib.tariff import SlotEnergy
from utility_tariffs_lib.tariffstore import layout

from custom_components.utility_tariffs.const import CONF_HOUSE_ENERGY, CONF_IMPORT_ENERGY
from custom_components.utility_tariffs.device_looks import Looks
from custom_components.utility_tariffs.device_prefs import DeviceList
from tests.support.building import build_store
from tests.support.devices import (
    HEATER,
    OVEN,
    beside,
    list_devices,
    plug_in,
    record_hours,
    record_level,
    record_minutes,
    show_sensor,
)
from tests.support.fixtures import flat
from tests.support.fuel import DATA, NOON, coordinator_of, setup_fuel
from tests.support.meters import HOUSE, METER, set_meter

METERS = {CONF_IMPORT_ENERGY: METER, CONF_HOUSE_ENERGY: HOUSE}
UTC = timezone.utc
FIRST = datetime(2026, 11, 4, 12, tzinfo=UTC)  # ten days before the tests' noon
DAY = timedelta(days=1)
BATTERY = {"device_class": "battery", "unit_of_measurement": "%", "state_class": "measurement"}
WARM = {"device_class": "temperature", "unit_of_measurement": "°C", "state_class": "measurement"}
WATTS = {"device_class": "power", "unit_of_measurement": "W"}

type Ask = Callable[..., Any]


@pytest.fixture(autouse=True)
def _enable_custom_integrations(recorder_mock: object, enable_custom_integrations: None) -> None:
    """Start the recorder before `hass`."""


@pytest.fixture
def use_plan(request: pytest.FixtureRequest, use_store: Callable[..., Path]) -> None:
    """Follow the plan given in place of the one the store has."""
    folder = use_store()
    (folder / "ie" / "p" / "plan" / "1.json").write_text(
        layout.dumps_tariff({**request.param, "areas": {
            "urban": {**request.param["areas"]["all"], "label": "Urban"}}}),
        "utf-8",
    )
    build_store(folder)


@pytest.fixture
async def ask(
    hass: HomeAssistant, hass_ws_client: Callable[..., Any], freezer: FrozenDateTimeFactory,
    use_store: Callable[..., Path],
) -> Ask:
    """A home that bought 1 kWh in each hour of eleven days, and a way to ask as the card does."""
    client = await hass_ws_client(hass)  # before time is frozen
    freezer.move_to(NOON)
    for entity_id in METERS.values():
        set_meter(hass, entity_id, 100.0)
    coordinator = coordinator_of(await setup_fuel(hass, DATA, METERS))
    at, energy = datetime(2026, 11, 3, tzinfo=UTC), SlotEnergy({"import": 6.0}, {"house": 6.0})
    while at < datetime(2026, 11, 14, 11, 30, tzinfo=UTC):
        coordinator.accountant.store.record(energy, at, at + timedelta(minutes=30))
        at += timedelta(minutes=30)
    coordinator.async_update_listeners()

    async def asked(command: str, **values: Any) -> Any:
        await client.send_json_auto_id(
            {"type": f"utility_tariffs/{command}", "key": coordinator.fuel.key} | values
        )
        reply = await client.receive_json()
        return reply["result"] if reply["success"] else reply["error"]["code"]

    return asked


async def _look(ask: Ask, sensor: str) -> dict[str, Any]:
    """What the page that chooses devices shows of a device."""
    listed = await ask("devices_list")
    [found] = [row for group in listed["groups"] for row in group["sensors"] if row["id"] == sensor]
    look: dict[str, Any] = found["look"]
    return look


async def test_a_device_is_known_by_its_name_and_shows_its_own_readings(
    hass: HomeAssistant, ask: Ask
) -> None:
    device, [energy] = plug_in(hass, "Washing machine", "Energy today")
    power = beside(hass, device, "sensor.wm_power", "5", "Power", **WATTS)
    status = beside(hass, device, "sensor.wm_status", "Rinse", "Program status")
    left = beside(hass, device, "sensor.wm_left", "35", "Remaining time", device_class="duration",
                  unit_of_measurement="min")
    await list_devices(hass, {"stat_consumption": energy})

    look = await _look(ask, energy)

    assert (look["kind"], look["icon"]) == ("washer", "mdi:washing-machine")
    assert look["shows"] == {"status": status, "power": power, "left": left}
    assert look["awake"] == ["06:00", "23:00"]
    # Nobody named it in the Energy dashboard, so it has its device's name.
    [device_row] = await DeviceList(hass).devices()
    assert device_row.name == "Washing machine"


async def test_the_kind_and_the_readings_can_be_changed(hass: HomeAssistant, ask: Ask) -> None:
    device, [energy] = plug_in(hass, "Socket 3", "Energy")
    beside(hass, device, "sensor.socket_power", "5", "Power", **WATTS)
    tank, _ = plug_in(hass, "Tank sensor")
    warm = beside(hass, tank, "sensor.tank_warm", "52", "Temperature", **WARM)
    await list_devices(hass, {"stat_consumption": energy})
    before = (await async_get_manager(hass)).data
    assert (await _look(ask, energy))["kind"] == "other"

    await ask("devices_change", change="kind", device=energy, kind="water")
    await ask("devices_change", change="reading", device=energy, role="temperature", entity=warm)
    listed = await ask("devices_change", change="reading", device=energy, role="power")

    look = await _look(ask, energy)
    assert (look["kind"], look["shows"]) == ("water", {"temperature": warm})  # and no power
    assert {"id": warm, "name": "Tank sensor: Temperature"} in listed["choices"]["temperature"]
    assert listed["kinds"]["dryer"]["awake"] and not listed["kinds"]["water"]["awake"]
    assert (await async_get_manager(hass)).data == before  # it is our own setting

    await ask("devices_change", change="awake", device=energy, awake=["07:00", "22:00"])
    assert (await _look(ask, energy))["awake"] == ["07:00", "22:00"]
    assert await ask("devices_change", change="awake", device=energy, awake=["7", "22:00"]) \
        == "invalid_format"
    assert await ask("devices_change", change="kind", device=energy, kind="rocket") \
        == "invalid_format"
    assert await ask("devices_change", change="kind", device="sensor.none", kind="tv") \
        == "not_found"


async def test_a_thermostat_gives_the_temperature_and_what_it_is_set_to(
    hass: HomeAssistant, ask: Ask
) -> None:
    device, [energy] = plug_in(hass, "Heat pump", "Energy")
    climate = beside(hass, device, "climate.living", "heat", "Living room")
    outside = beside(hass, device, "sensor.hp_outdoor", "5", "Outdoor temperature", **WARM)
    await list_devices(hass, {"stat_consumption": energy})

    assert (await _look(ask, energy))["shows"] == {
        "status": climate, "temperature": climate, "target": climate,
    }
    target = beside(hass, device, "number.hp_target", "21", "Target temperature",
                    unit_of_measurement="°C")
    inside = beside(hass, device, "sensor.hp_room", "20", "Room temperature", **WARM)
    found = (await _look(ask, energy))["shows"]
    assert (found["temperature"], found["target"]) == (inside, target)
    assert outside not in found.values()


async def test_a_fridge_shows_both_its_temperatures(hass: HomeAssistant, ask: Ask) -> None:
    device, [energy] = plug_in(hass, "Fridge freezer", "Energy")
    cool = beside(hass, device, "sensor.fridge_freezer_top", "4", "Top temperature", **WARM)
    cold = beside(hass, device, "sensor.fridge_freezer_low", "-18", "Freezer temperature", **WARM)
    await list_devices(hass, {"stat_consumption": energy})

    assert (await _look(ask, energy))["shows"] == {"temperature": cool, "freezer": cold}


async def test_a_socket_of_a_strip_shows_its_own_power_and_switch(
    hass: HomeAssistant, ask: Ask
) -> None:
    device, [router, server] = plug_in(hass, "Strip", "Router energy", "Server energy")
    for socket, watts in (("lamp", "6"), ("router", "15"), ("server", "23")):
        beside(hass, device, f"sensor.strip_{socket}_power", watts, f"{socket} power", **WATTS)
        beside(hass, device, f"switch.strip_{socket}", "on", socket)
    await list_devices(hass, {"stat_consumption": router}, {"stat_consumption": server})

    await ask("devices_change", change="kind", device=server, kind="tv")

    assert (await _look(ask, router))["shows"]["power"] == "sensor.strip_router_power"
    assert (await _look(ask, server))["shows"] == {
        "status": "switch.strip_server", "power": "sensor.strip_server_power",
    }


async def test_a_child_lock_is_not_the_status(hass: HomeAssistant, ask: Ask) -> None:
    device, [energy] = plug_in(hass, "TV", "Energy")
    lock = beside(hass, device, "switch.tv_child_lock", "off", "Child lock", EntityCategory.CONFIG)
    await list_devices(hass, {"stat_consumption": energy})
    assert (await _look(ask, energy))["shows"] == {}

    socket = beside(hass, device, "switch.plug_socket", "on", "Socket")
    assert (await _look(ask, energy))["shows"] == {"status": socket}
    await ask("devices_change", change="reading", device=energy, role="status", entity=lock)
    assert (await _look(ask, energy))["shows"] == {"status": lock}  # someone chose it


@pytest.mark.parametrize(("others", "found"), [
    ({"real_mileage": ("24821", "total_increasing")}, "real_mileage"),
    ({"real_mileage": ("24821", None)}, "odometer_km"),  # no history to take a distance from
    ({"real_mileage": ("unavailable", "total_increasing")}, "odometer_km"),
])
async def test_the_odometer_is_the_highest_with_a_history(
    hass: HomeAssistant, others: dict[str, tuple[str, str | None]], found: str
) -> None:
    device, _ = plug_in(hass, "Car")
    level = beside(hass, device, "sensor.car_level", "71", "Battery level", **BATTERY)
    readings = {"odometer_km": ("24.821", "measurement"), **others}
    for name, (state, counts) in readings.items():
        kept = {"state_class": counts} if counts else {}
        beside(hass, device, f"sensor.{name}", state, name, unit_of_measurement="km", **kept)

    assert Looks(hass, {}).car(level).odometer == f"sensor.{found}"


def _car(hass: HomeAssistant, name: str, own: str) -> str:
    """A car with its battery level, its plug and its odometer: the id of the level."""
    device, _ = plug_in(hass, name)
    beside(hass, device, f"binary_sensor.{own}_charging", "on", "Charging",
           device_class="battery_charging")
    beside(hass, device, f"binary_sensor.{own}_plug", "on", "Plugged in", device_class="plug")
    beside(hass, device, f"sensor.{own}_odometer", "12000", "Odometer",
           unit_of_measurement="km", device_class="distance")
    return beside(hass, device, f"sensor.{own}_level", "71", "Battery level", **BATTERY)


async def test_each_car_costs_what_went_into_it(hass: HomeAssistant, ask: Ask) -> None:
    blue, red = _car(hass, "Blue car", "blue"), _car(hass, "Red car", "red")
    phone, _ = plug_in(hass, "Phone")
    beside(hass, phone, "sensor.phone_level", "50", "Battery", **BATTERY)
    _device, [energy] = plug_in(hass, "Car charger", "Energy")
    await list_devices(hass, {"stat_consumption": energy})
    night = datetime(2026, 11, 13, tzinfo=UTC)
    # 01:00 to 03:00 into the blue car, and an hour at 20:00 that fits neither.
    await record_hours(hass, energy, night, [0, 6, 6, 0, *[0] * 16, 6, 0, 0])
    await record_level(hass, blue, night, [40, 45, 55, 60, *[60] * 19])
    await record_level(hass, red, night, [80] * 23)
    await record_level(hass, "sensor.blue_odometer", night - DAY * 3, [12000] * 24 + [12150] * 48,
                       unit="km")

    listed = await ask("devices_list")
    assert [(car["name"], car["car"]) for car in listed["cars"]] == [
        ("Blue car", True), ("Phone", False), ("Red car", True),
    ]
    for level in (blue, red):
        await ask("devices_change", change="car", device=energy, entity=level)
    [row] = (await ask("devices"))["costs"]["devices"]

    assert row["look"]["cars"][0] == {
        "id": blue, "name": "Blue car", "charging": "binary_sensor.blue_charging",
        "plugged": "binary_sensor.blue_plug",
    }
    assert row["cars"] == [
        {"id": blue, "kwh": 12.0, "cost": 1.8, "driven": 150, "unit": "km"},  # at the night rate, 0.15
        {"id": red, "kwh": 0.0, "cost": 0.0, "driven": 0, "unit": "km"},
    ]
    assert row["cost"] == pytest.approx(1.8 + 6 * 0.3)

    await ask("devices_change", change="car", device=energy, entity=blue, here=False)
    [row] = (await ask("devices"))["costs"]["devices"]
    assert [car["id"] for car in row["cars"]] == [red]


def _runs_at(hour: int, kwh: float) -> list[float]:
    """Ten days of five-minute steps from noon, with an hour's run at *hour* each day."""
    steps = [0.0] * (288 * 10 - 1)
    for day in range(10):
        first = day * 288 + ((hour - 12) % 24) * 12
        steps[first:first + 12] = [kwh / 12] * 12
    return steps


async def test_a_dryer_is_told_when_to_run_and_what_that_saves(
    hass: HomeAssistant, ask: Ask
) -> None:
    _device, [energy] = plug_in(hass, "Tumble dryer", "Energy")
    show_sensor(hass, OVEN, "Oven")
    await list_devices(hass, {"stat_consumption": energy}, {"stat_consumption": OVEN})
    await record_minutes(hass, energy, FIRST, _runs_at(19, 2.4))

    more = await ask("device_more", device=energy)
    ways = await ask("device_ways")

    assert len(more["runs"]) == 5
    assert more["runs"][0]["start"] == "2026-11-13T19:00:00+00:00"
    assert more["runs"][0]["cost"] == pytest.approx(2.4 * 0.3, abs=0.005)
    [tip] = more["tips"]
    assert (tip["kind"], tip["at"], tip["count"], tip["of"]) == ("other_time", 7 * 60, 10, 10)
    assert tip["saving"] == pytest.approx(10 * 2.4 * 0.15, abs=0.02)
    assert [(way["id"], way["name"], way["saving"]) for way in ways] == [
        (energy, "Tumble dryer", tip["saving"]),
    ]
    assert await ask("device_more", device="sensor.none") == {"runs": [], "warm": None, "tips": []}
    assert await ask("device_ways", key="gone") == "not_found"

    # Someone who is up late sees advice for that at once.
    await ask("devices_change", change="awake", device=energy, awake=["18:00", "02:00"])
    [tip] = (await ask("device_more", device=energy))["tips"]
    assert tip["at"] == 23 * 60


async def test_a_run_of_the_charger_names_its_car(hass: HomeAssistant, ask: Ask) -> None:
    blue = _car(hass, "Blue car", "blue")
    _device, [energy] = plug_in(hass, "Car charger", "Energy")
    await list_devices(hass, {"stat_consumption": energy})
    await ask("devices_change", change="car", device=energy, entity=blue)
    start = datetime(2026, 11, 13, 1, tzinfo=UTC)
    await record_minutes(hass, energy, start - timedelta(hours=1), [0.0] * 12 + [0.5] * 24 + [0.0] * 12)
    filling = [40.0] * 12 + [40 + i for i in range(24)] + [64.0] * 12
    await record_level(hass, blue, start - timedelta(hours=1), filling, minutes=True)

    [run] = (await ask("device_more", device=energy))["runs"]

    assert (run["car"], run["from"], run["to"], run["kwh"]) == ("Blue car", 40, 64, 12.0)


async def test_a_water_heater_shows_its_temperature_today(hass: HomeAssistant, ask: Ask) -> None:
    device, [energy] = plug_in(hass, "Water heater", "Energy")
    warm = beside(hass, device, "sensor.wh_warm", "50", "Water temperature", **WARM)
    await list_devices(hass, {"stat_consumption": energy})
    steps = 144 - 1
    today = datetime(2026, 11, 14, tzinfo=UTC)
    await record_minutes(hass, energy, today, [0.0] * 24 + [0.25] * 12 + [0.0] * (steps - 36))
    await record_level(hass, warm, today, [45.0] * 24 + [45 + i for i in range(12)]
                       + [57.0] * (steps - 36), minutes=True, unit="°C")

    more = await ask("device_more", device=energy)

    assert more["warm"]["start"] == "2026-11-14T00:00:00+00:00"
    assert more["warm"]["read"][0] == ["2026-11-14T00:00:00+00:00", 45.0]
    assert more["warm"]["ran"] == [["2026-11-14T02:00:00+00:00", "2026-11-14T03:00:00+00:00"]]
    assert (more["runs"][0]["from"], more["runs"][0]["to"]) == (45, 57)


@pytest.mark.parametrize("unit", ["°C", "°F"])
async def test_a_tank_that_cools_fast_is_told_in_celsius(
    hass: HomeAssistant, ask: Ask, unit: str
) -> None:
    device, [energy] = plug_in(hass, "Water heater", "Energy")
    warm = beside(hass, device, "sensor.wh_warm", "50", "Water temperature",
                  **{**WARM, "unit_of_measurement": unit})
    await list_devices(hass, {"stat_consumption": energy})
    await record_minutes(hass, energy, FIRST, [0.0] * 288 * 9)
    cooling = [60 - 2 * ((i % 288) / 12) for i in range(288 * 9)]
    await record_level(hass, warm, FIRST, [c if unit == "°C" else c * 1.8 + 32 for c in cooling],
                       minutes=True, unit=unit)

    [tip] = (await ask("device_more", device=energy))["tips"]

    assert (tip["kind"], tip["degrees"]) == ("tank_cools", 2.0)


def _forecast(hass: HomeAssistant, wet: int | None, *, fails: bool = False) -> None:
    """Tomorrow's weather: sunny and 15 degrees, but for one *wet* hour."""
    hass.states.async_set("weather.home", "sunny", {"supported_features": 2})
    start = datetime(2026, 11, 15, tzinfo=UTC)

    async def answer(_call: ServiceCall) -> dict[str, Any]:
        if fails:
            raise HomeAssistantError("no forecast")
        return {"weather.home": {"forecast": [
            {"datetime": (start + timedelta(hours=hour)).isoformat(), "temperature": 15,
             "condition": "rainy" if hour == wet else "sunny", "precipitation": 0,
             "precipitation_probability": 0}
            for hour in range(24)
        ]}}

    hass.services.async_register(
        "weather", "get_forecasts", answer, supports_response=SupportsResponse.ONLY
    )


@pytest.mark.parametrize(("wet", "fails", "hours"), [
    (None, False, ("09", "18")), (11, False, ("12", "18")), (13, False, None), (None, True, None),
])
async def test_a_dry_day_tomorrow_is_a_day_without_the_dryer(
    hass: HomeAssistant, ask: Ask, wet: int | None, fails: bool, hours: tuple[str, str] | None
) -> None:
    _forecast(hass, wet, fails=fails)
    _device, [energy] = plug_in(hass, "Tumble dryer", "Energy")
    await list_devices(hass, {"stat_consumption": energy})
    await record_minutes(hass, energy, FIRST, _runs_at(19, 2.4))

    tips = {tip["kind"]: tip for tip in (await ask("device_more", device=energy))["tips"]}

    assert ("dry_outside" in tips) is (hours is not None)
    if hours:
        tip = tips["dry_outside"]
        assert (tip["from"][11:13], tip["to"][11:13]) == hours
        assert tip["each"] == pytest.approx(0.72)


DEMAND = {"kind": "sum", "of": {
    "energy": {"kind": "energy_by_band"}, "peak": {"kind": "demand", "window": "peak", "price": "10"},
}}


async def _at_the_peak(hass: HomeAssistant, heater: float) -> None:
    """The oven and the heater in the hour that holds the highest half hour of this bill."""
    [entry] = hass.config_entries.async_entries("utility_tariffs")
    evening = datetime(2026, 11, 12, 18, tzinfo=UTC)
    coordinator = coordinator_of(entry)
    coordinator.accountant.store.record(
        SlotEnergy({"import": 3.0}, {"house": 3.0}), evening, evening + timedelta(minutes=30)
    )
    coordinator.async_update_listeners()
    show_sensor(hass, OVEN, "Oven")
    show_sensor(hass, HEATER, "Heater")
    await list_devices(hass, {"stat_consumption": OVEN}, {"stat_consumption": HEATER})
    await record_hours(hass, OVEN, evening, [3.0, 0.0])
    await record_hours(hass, HEATER, evening, [heater, 0.0])


@pytest.mark.parametrize("use_plan", [flat("0.25", bill={"total": DEMAND})], indirect=True)
async def test_two_big_devices_at_the_peak_are_named(
    hass: HomeAssistant, use_plan: None, ask: Ask
) -> None:
    await _at_the_peak(hass, heater=2.0)

    [tip] = (await ask("device_more", device=OVEN))["tips"]

    assert (tip["kind"], tip["kw"], tip["other"]) == ("peak", 18.0, HEATER)
    assert tip["when"] == "2026-11-12T18:00:00+00:00"
    assert (await ask("device_more", device=HEATER))["tips"] == []


@pytest.mark.parametrize("use_plan", [flat("0.25", bill={"total": DEMAND})], indirect=True)
async def test_one_big_device_at_the_peak_has_nobody_to_wait_for(
    hass: HomeAssistant, use_plan: None, ask: Ask
) -> None:
    await _at_the_peak(hass, heater=0.1)

    assert (await ask("device_more", device=OVEN))["tips"] == []


async def test_a_plan_with_no_charge_for_a_peak_says_nothing_of_one(
    hass: HomeAssistant, ask: Ask
) -> None:
    await _at_the_peak(hass, heater=2.0)

    assert (await ask("device_more", device=OVEN))["tips"] == []
