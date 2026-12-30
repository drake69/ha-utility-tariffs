"""What water, gas and heating oil went on, asked for as the page asks for it."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.core import HomeAssistant
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import MockUser
from pytest_homeassistant_custom_component.components.recorder.common import (
    async_wait_recording_done,
)
from utility_tariffs_lib.tariff import SlotEnergy

from custom_components.utility_tariffs.const import CONF_IMPORT_ENERGY, DOMAIN
from custom_components.utility_tariffs.strategy import USES_FILE, USES_PATH
from tests.support.devices import (
    beside,
    list_devices,
    plug_in,
    record_hours,
    record_level,
    record_minutes,
)
from tests.support.fuel import DATA, GAS, NOON, WATER, coordinator_of, setup_fuel
from tests.support.meters import set_meter
from tests.support.utility import add_first

UTC = timezone.utc
METER = "sensor.main_meter"
HALF, HOUR, DAY = timedelta(minutes=30), timedelta(hours=1), timedelta(days=1)
NOW = datetime(2026, 11, 14, 12, tzinfo=UTC)
TODAY = datetime(2026, 11, 14, tzinfo=UTC)
FIRST = TODAY - 9 * DAY
ELECTRICITY = {**DATA, "tariff": "flat", "area": "all", "name": "Elec Flat"}


@pytest.fixture(autouse=True)
def _enable_custom_integrations(recorder_mock: object, enable_custom_integrations: None) -> None:
    """Start the recorder before `hass`."""


@pytest.fixture(autouse=True)
async def _home(hass: HomeAssistant, freezer: FrozenDateTimeFactory, stores: Any) -> None:
    freezer.move_to(NOON)
    await hass.config.async_set_time_zone("Europe/Dublin")
    hass.config.currency, hass.config.country = "EUR", "IE"


def _book(coordinator: Any, used: float, since: datetime = FIRST) -> None:
    """The same use in every half hour from *since* until now."""
    cursor = since
    while cursor < NOW:
        coordinator.accountant.store.record(
            SlotEnergy(flows={"import": used}, loads={}), cursor, cursor + HALF
        )
        cursor += HALF


async def _follow(hass: HomeAssistant, data: dict[str, str], unit: str = "m³") -> Any:
    set_meter(hass, METER, 100.0, unit)
    return coordinator_of(await setup_fuel(hass, data, {CONF_IMPORT_ENERGY: METER}), data["service"])


async def _oil(hass: HomeAssistant, unit: str = "L") -> Any:
    set_meter(hass, METER, 100.0, unit)
    await add_first(hass, "Heating oil", unit, {CONF_IMPORT_ENERGY: METER})
    return coordinator_of(hass.config_entries.async_entries(DOMAIN)[0], "custom")


async def _ask(
    hass_ws_client: Callable[..., Any], coordinator: Any, command: str = "uses", **more: Any
) -> dict[str, Any]:
    client = await hass_ws_client()
    await client.send_json_auto_id(
        {"type": f"{DOMAIN}/{command}", "key": coordinator.fuel.key, **more}
    )
    answer: dict[str, Any] = await client.receive_json()
    return answer


def _boiler(hass: HomeAssistant, name: str = "Boiler") -> tuple[str, dict[str, str]]:
    """A boiler that says what it does, at rest."""
    device, _ = plug_in(hass, name)
    return device, {
        "heating": beside(hass, device, "binary_sensor.boiler_ch", "off", "Central heating"),
        "hot_water": beside(hass, device, "binary_sensor.boiler_dhw", "off", "Hot water"),
        "flow": beside(hass, device, "sensor.boiler_flow", "75", "Flow temperature",
                       unit_of_measurement="°C", device_class="temperature"),
    }


async def _runs(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, *spans: tuple[str, datetime, datetime]
) -> None:
    """Turn entities on and off as the recorder would have seen it, then come back to now."""
    turns = sorted((at, entity, state) for entity, on, off in spans
                   for at, state in ((on, "on"), (off, "off")))
    for at, entity, state in turns:
        freezer.move_to(at)
        hass.states.async_set(entity, state, hass.states.get(entity).attributes)  # type: ignore[union-attr]
        await hass.async_block_till_done()
    freezer.move_to(NOW)
    await async_wait_recording_done(hass)


# ---- Water ----


async def test_each_water_device_has_its_part_and_the_home_the_rest(
    hass: HomeAssistant, hass_ws_client: Callable[..., Any]
) -> None:
    coordinator = await _follow(hass, WATER)
    _book(coordinator, 0.01)  # 480 litres a day
    await record_hours(hass, "sensor.shower", TODAY, [0, 0, 50, 0, 40], litres=True)
    await record_hours(hass, "sensor.garden", TODAY, [0, 0, 60], litres=True)
    minutes = [0.0] * 288
    minutes[24:26], minutes[48] = [30.0, 20.0], 40.0
    await record_minutes(hass, "sensor.shower", TODAY - DAY, minutes, litres=True)
    await list_devices(hass, device_consumption_water=[
        {"stat_consumption": "sensor.shower", "name": "Shower"},
        {"stat_consumption": "sensor.garden", "name": "Garden"},
    ])

    found = (await _ask(hass_ws_client, coordinator))["result"]

    assert (found["use"], found["unit"], found["days"], found["tank"]) == ("water", "m³", 10, None)
    assert [(row["id"], row["used"]) for row in found["parts"]] == [
        ("sensor.shower", 0.09), ("sensor.garden", 0.06), ("rest", 4.41),
    ]
    shower, garden, rest = found["parts"]
    assert (shower["name"], shower["icon"]) == ("Shower", "mdi:shower-head")
    assert (shower["times"], shower["each"]) == (2, 45)
    assert (garden["icon"], garden["times"], garden["each"]) == ("mdi:sprinkler-variant", 0, None)
    price = rest["cost"] / rest["used"]
    assert shower["cost"] == pytest.approx(0.09 * price, abs=0.01)
    assert found["setup"] == {"now": {}, "roles": []}


async def test_a_device_inside_another_is_counted_once(
    hass: HomeAssistant, hass_ws_client: Callable[..., Any]
) -> None:
    coordinator = await _follow(hass, WATER)
    _book(coordinator, 0.01)
    await record_hours(hass, "sensor.bathroom", TODAY, [80], litres=True)
    await record_hours(hass, "sensor.shower", TODAY, [50], litres=True)
    await list_devices(hass, device_consumption_water=[
        {"stat_consumption": "sensor.bathroom"},
        {"stat_consumption": "sensor.shower", "included_in_stat": "sensor.bathroom"},
    ])

    parts = (await _ask(hass_ws_client, coordinator))["result"]["parts"]

    assert {row["id"]: row["used"] for row in parts} == {
        "sensor.shower": 0.05, "sensor.bathroom": 0.03, "rest": 4.48,
    }


async def test_water_that_runs_all_night_is_told_with_its_cost(
    hass: HomeAssistant, hass_ws_client: Callable[..., Any]
) -> None:
    coordinator = await _follow(hass, WATER)
    _book(coordinator, 0.01)

    found = (await _ask(hass_ws_client, coordinator))["result"]

    assert found["parts"] == []  # no device has a meter of its own
    [tip] = found["tips"]
    assert (tip["kind"], tip["litres"], tip["nights"]) == ("never_stops", 20, 10)
    assert tip["month"] > 0


async def test_a_home_with_no_meter_or_recorded_use_is_told_nothing(
    hass: HomeAssistant, hass_ws_client: Callable[..., Any]
) -> None:
    coordinator = coordinator_of(await setup_fuel(hass, WATER), "water")

    found = (await _ask(hass_ws_client, coordinator))["result"]

    assert (found["parts"], found["tips"], found["days"]) == ([], [], 0)


# ---- Gas ----


async def test_gas_is_split_by_what_the_boiler_was_doing(
    hass: HomeAssistant, hass_ws_client: Callable[..., Any], freezer: FrozenDateTimeFactory
) -> None:
    freezer.move_to(FIRST)
    _, boiler = _boiler(hass)
    await _runs(
        hass, freezer, (boiler["heating"], TODAY + 2 * HOUR, TODAY + 4 * HOUR),
        (boiler["hot_water"], TODAY + 6 * HOUR, TODAY + 7 * HOUR),
    )
    coordinator = await _follow(hass, GAS)
    _book(coordinator, 1.0, TODAY)

    found = (await _ask(hass_ws_client, coordinator))["result"]

    assert found["use"] == "gas"
    assert {row["id"]: row["used"] for row in found["parts"]} == {
        "heating": 5, "hot_water": 3, "rest": 16,
    }
    assert found["parts"][0]["entity"] == boiler["heating"]
    assert found["setup"]["now"] == boiler
    [tip] = found["tips"]
    assert tip == {"kind": "lower_flow", "saving": None, "flow": 75, "to": 65, "tank": True}


async def test_the_flow_is_the_usual_one_while_the_boiler_was_on(
    hass: HomeAssistant, hass_ws_client: Callable[..., Any]
) -> None:
    _, boiler = _boiler(hass)
    await record_level(
        hass, boiler["flow"], NOW - 8 * HOUR, [20, 72, 70, 71, 25, 20, 80], unit="°C"
    )
    hass.states.async_set(
        boiler["flow"], "21", {"unit_of_measurement": "°C", "friendly_name": "Flow temperature"}
    )
    coordinator = await _follow(hass, GAS)

    [tip] = (await _ask(hass_ws_client, coordinator))["result"]["tips"]

    assert tip["flow"] == 72  # the hours it was cold do not count


async def test_a_thermostat_says_when_it_heats(
    hass: HomeAssistant, hass_ws_client: Callable[..., Any], freezer: FrozenDateTimeFactory
) -> None:
    freezer.move_to(TODAY)
    hass.states.async_set("climate.hall", "heat", {"hvac_action": "heating"})
    await hass.async_block_till_done()
    freezer.move_to(NOW)
    await async_wait_recording_done(hass)
    coordinator = await _follow(hass, GAS)
    _book(coordinator, 1.0, TODAY)

    answer = await _ask(
        hass_ws_client, coordinator, "uses_change", role="heating", entity="climate.hall"
    )

    assert [(row["id"], row["used"]) for row in answer["result"]["parts"]] == [("heating", 24)]


async def test_the_cheaper_fuel_is_told_once_hot_water_is_kept_in_a_tank(
    hass: HomeAssistant, hass_ws_client: Callable[..., Any]
) -> None:
    await setup_fuel(hass, ELECTRICITY)
    coordinator = await _follow(hass, GAS)
    _book(coordinator, 1.0, TODAY)
    before = await _ask(hass_ws_client, coordinator)

    after = await _ask(hass_ws_client, coordinator, "uses_change", role="stored", stored="yes")

    assert before["result"]["tips"] == []
    [tip] = after["result"]["tips"]
    assert tip["kind"] == "boiler_cheaper"
    assert tip["boiler"] < tip["electric"] == pytest.approx(0.25)


async def test_gas_is_judged_by_the_weather(
    hass: HomeAssistant, hass_ws_client: Callable[..., Any]
) -> None:
    first = TODAY - 50 * DAY
    outside = [2.0 + day % 9 for day in range(50)]
    hass.states.async_set("sensor.outside", "5", {
        "unit_of_measurement": "°C", "device_class": "temperature",
        "friendly_name": "Outside temperature",
    })
    await record_level(
        hass, "sensor.outside", first, [warm for warm in outside for _ in range(24)], unit="°C"
    )
    coordinator = await _follow(hass, GAS)
    for index, warm in enumerate(outside):
        start = first + DAY * index
        used = (5 + 2 * (15.5 - warm)) * (1.3 if index >= 36 else 1)
        for half in range(48):
            coordinator.accountant.store.record(
                SlotEnergy(flows={"import": used / 48}, loads={}),
                start + HALF * half, start + HALF * (half + 1),
            )

    found = (await _ask(hass_ws_client, coordinator))["result"]

    assert found["setup"]["now"] == {"outside": "sensor.outside"}
    [tip] = found["tips"]
    assert (tip["kind"], tip["percent"], tip["days"]) == ("more_for_weather", 30, 14)


# ---- Choosing ----


async def test_a_choice_is_kept_and_an_empty_one_stops_the_guess(
    hass: HomeAssistant, hass_ws_client: Callable[..., Any]
) -> None:
    _, boiler = _boiler(hass)
    hass.states.async_set("switch.pump", "off", {"friendly_name": "Pump"})
    coordinator = await _follow(hass, GAS)

    await _ask(hass_ws_client, coordinator, "uses_change", role="heating", entity="switch.pump")
    answer = await _ask(hass_ws_client, coordinator, "uses_change", role="flow")

    now = answer["result"]["setup"]["now"]
    assert now == {"heating": "switch.pump", "hot_water": boiler["hot_water"], "flow": None}
    assert answer["result"]["tips"] == []
    again = await _ask(hass_ws_client, coordinator)
    assert again["result"]["setup"]["now"] == now


async def test_only_what_fits_a_reading_is_offered(
    hass: HomeAssistant, hass_ws_client: Callable[..., Any]
) -> None:
    _, boiler = _boiler(hass)
    hass.states.async_set("sensor.oil", "60", {"unit_of_measurement": "%"})
    hass.states.async_set("sensor.phone", "60", {
        "unit_of_measurement": "%", "device_class": "battery",
    })
    coordinator = await _oil(hass)

    choices = (await _ask(hass_ws_client, coordinator, "uses_choices"))["result"]

    assert set(choices) == {"tank", "heating", "hot_water", "flow", "outside"}
    # The meter counts litres too, so it could be the level of a tank.
    assert "sensor.oil" in {row["id"] for row in choices["tank"]}
    assert "sensor.phone" not in {row["id"] for row in choices["tank"]}
    assert {"id": boiler["flow"], "name": "Boiler: Flow temperature"} in choices["flow"]
    assert [row["id"] for row in choices["hot_water"]] == [
        boiler["heating"], boiler["hot_water"],
    ]


async def test_two_boiler_parts_on_two_devices_are_not_guessed(
    hass: HomeAssistant, hass_ws_client: Callable[..., Any]
) -> None:
    for name in ("Heating", "Hot water"):
        device, _ = plug_in(hass, name)
        beside(hass, device, f"binary_sensor.{name.replace(' ', '_')}", "off", name)
    coordinator = await _follow(hass, GAS)

    assert (await _ask(hass_ws_client, coordinator))["result"]["setup"]["now"] == {}


async def test_only_an_administrator_can_choose(
    hass: HomeAssistant, hass_ws_client: Callable[..., Any], hass_admin_user: MockUser
) -> None:
    coordinator = await _follow(hass, GAS)
    hass_admin_user.groups = []

    seen = await _ask(hass_ws_client, coordinator)
    choices = await _ask(hass_ws_client, coordinator, "uses_choices")
    change = await _ask(hass_ws_client, coordinator, "uses_change", role="stored", stored="yes")

    assert seen["success"]
    assert choices["error"]["code"] == change["error"]["code"] == "unauthorized"


@pytest.mark.parametrize("command", ["uses", "uses_choices", "uses_change"])
async def test_a_tariff_that_is_not_there_is_refused(
    hass: HomeAssistant, hass_ws_client: Callable[..., Any], command: str
) -> None:
    await _follow(hass, GAS)
    more = {"role": "stored"} if command == "uses_change" else {}
    client = await hass_ws_client()

    await client.send_json_auto_id({"type": f"{DOMAIN}/{command}", "key": "gone", **more})

    assert (await client.receive_json())["error"]["code"] == "not_found"


async def test_electricity_has_none_of_this(
    hass: HomeAssistant, hass_ws_client: Callable[..., Any]
) -> None:
    coordinator = coordinator_of(await setup_fuel(hass, ELECTRICITY))

    assert (await _ask(hass_ws_client, coordinator))["result"] is None
    refused = await _ask(hass_ws_client, coordinator, "uses_choices")
    assert refused["error"]["code"] == "not_found"


async def test_the_choices_go_with_the_integration(
    hass: HomeAssistant, hass_ws_client: Callable[..., Any], hass_storage: dict[str, Any]
) -> None:
    coordinator = await _follow(hass, GAS)
    await _ask(hass_ws_client, coordinator, "uses_change", role="stored", stored="no")
    assert hass_storage[f"{DOMAIN}.uses"]["data"] == {coordinator.fuel.key: {"stored": "no"}}

    await hass.config_entries.async_remove(hass.config_entries.async_entries(DOMAIN)[0].entry_id)
    await hass.async_block_till_done()

    assert f"{DOMAIN}.uses" not in hass_storage


# ---- A tank ----


def _level(hass: HomeAssistant, value: str, unit: str) -> None:
    hass.states.async_set("sensor.oil_tank", value, {
        "unit_of_measurement": unit, "friendly_name": "Oil tank",
    })


async def test_a_tank_says_how_long_it_lasts(
    hass: HomeAssistant, hass_ws_client: Callable[..., Any]
) -> None:
    held = [900.0 - 10 * (hour // 24) for hour in range(12 * 24)]
    await record_level(hass, "sensor.oil_tank", TODAY - 12 * DAY, held, unit="L")
    _level(hass, "790", "L")
    coordinator = await _oil(hass)

    found = (await _ask(hass_ws_client, coordinator))["result"]

    assert (found["use"], found["unit"]) == ("tank", "L")
    assert found["tank"] == {
        "amount": 790, "percent": None, "a_day": 10, "days": 79, "order_in": 65,
    }


async def test_a_level_in_percent_needs_the_size_of_the_tank(
    hass: HomeAssistant, hass_ws_client: Callable[..., Any]
) -> None:
    held = [90.0 - hour // 24 for hour in range(12 * 24)]
    await record_level(hass, "sensor.oil_tank", TODAY - 12 * DAY, held)
    _level(hass, "79", "%")
    coordinator = await _oil(hass)

    share = (await _ask(hass_ws_client, coordinator))["result"]["tank"]
    sized = (await _ask(
        hass_ws_client, coordinator, "uses_change", role="capacity", capacity=1000
    ))["result"]["tank"]

    assert share == {"amount": None, "percent": 79, "a_day": None, "days": 79, "order_in": 65}
    assert sized == {"amount": 790, "percent": 79, "a_day": 10, "days": 79, "order_in": 65}


async def test_a_tank_that_falls_at_rest_is_told(
    hass: HomeAssistant, hass_ws_client: Callable[..., Any], freezer: FrozenDateTimeFactory
) -> None:
    freezer.move_to(FIRST)
    _, boiler = _boiler(hass)
    await _runs(hass, freezer, *(
        (boiler["heating"], TODAY - DAY * day + 6 * HOUR, TODAY - DAY * day + 7 * HOUR)
        for day in range(1, 4)
    ))
    await record_level(
        hass, "sensor.oil_tank", TODAY - 4 * DAY, [900 - 2.0 * h for h in range(100)], unit="L"
    )
    _level(hass, "700", "L")
    coordinator = await _oil(hass)

    tips = (await _ask(hass_ws_client, coordinator))["result"]["tips"]

    assert [tip["kind"] for tip in tips] == ["tank_falls", "lower_flow"]
    assert tips[0]["count"] >= 2


async def test_a_tank_that_cannot_be_read_is_left_out(
    hass: HomeAssistant, hass_ws_client: Callable[..., Any]
) -> None:
    _level(hass, "unavailable", "L")
    coordinator = await _oil(hass)

    assert (await _ask(hass_ws_client, coordinator))["result"]["tank"] is None


async def test_the_script_is_served(
    hass: HomeAssistant, hass_client: Callable[..., Any], use_store: Callable[..., Path]
) -> None:
    assert await async_setup_component(hass, "http", {})
    await setup_fuel(hass)

    script = await (await hass_client()).get(USES_PATH)

    assert await script.text() == USES_FILE.read_text(encoding="utf-8")
