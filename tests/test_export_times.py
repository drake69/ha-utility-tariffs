"""When selling pays most, and the two plans of a pair apart, on a real Home Assistant."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from freezegun.api import FrozenDateTimeFactory
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from utility_tariffs_lib.tariffstore import folder_reader

from tests.support.building import build_store
from tests.support.fixtures import tariff, write_store
from tests.support.fuel import DATA, NOON, setup_fuel, state_of
from tests.support.manual import BASE

EVENING = {"name": "Evening", "rate": 0.15, "start": "16:00:00", "end": "19:00:00",
           "holidays": "normal"}
RATES = {**BASE, "discount_months": 0, "timezone": "Europe/Dublin", "periods": [],
         "export_rate": 0.05}
ACTIVE = "binary_sensor.electricity_tariff_best_export_time_active"


async def _follow(hass: HomeAssistant, **rates: object) -> None:
    await setup_fuel(
        hass, {"manual": {**RATES, **rates}, "name": "Mine", "entity_key": "manual"}
    )


async def test_the_best_time_to_sell_is_the_dearest_export_stretch(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, use_store: Callable[..., Path]
) -> None:
    freezer.move_to(NOON)
    await _follow(hass, export_periods=[EVENING])

    assert state_of(hass, "best_export_start") == "2026-11-14T16:00:00+00:00"
    assert state_of(hass, "best_export_end") == "2026-11-14T19:00:00+00:00"
    assert float(state_of(hass, "next_export_price")) == 0.15
    following = hass.states.get("sensor.electricity_tariff_next_export_price")
    assert following is not None
    assert following.attributes["starts"] == "2026-11-14T16:00:00+00:00"
    active = hass.states.get(ACTIVE)
    assert active is not None and active.state == "off"


async def test_the_best_time_to_sell_is_active_while_it_lasts(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, use_store: Callable[..., Path]
) -> None:
    freezer.move_to(NOON.replace("12:00", "17:10"))
    await _follow(hass, export_periods=[EVENING])

    active = hass.states.get(ACTIVE)
    assert active is not None and active.state == "on"
    assert state_of(hass, "export_rate_band") == "Evening"


async def test_one_export_price_all_day_has_no_best_time_and_shows_none(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, use_store: Callable[..., Path]
) -> None:
    freezer.move_to(NOON)
    await _follow(hass)

    registry = er.async_get(hass)
    for entity_id in ("sensor.electricity_tariff_best_export_start", ACTIVE):
        entry = registry.async_get(entity_id)
        assert entry is not None and entry.disabled_by is er.RegistryEntryDisabler.INTEGRATION
        assert hass.states.get(entity_id) is None


async def test_each_plan_of_a_pair_shows_its_own_band_and_price(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, use_store: Callable[..., Path],
    tmp_path: Path,
) -> None:
    folder = write_store(tmp_path / "pair", {
        "grid/net/1.json": tariff(name="Network", provider="Grid Co", component="network"),
        "sup/energy/1.json": tariff(
            name="Energy", provider="Supply Co", component="supply",
            bands=[{"name": "All day"}],
            areas={"all": {"standing": "0", "rates": {"All day": "0.1"}}},
        ),
    })
    build_store(folder)
    use_store(folder_reader(folder))
    freezer.move_to(NOON)

    await setup_fuel(hass, {
        **DATA, "provider": "grid", "tariff": "net",
        "supply_provider": "sup", "supply_tariff": "energy", "supply_area": "all",
    })

    assert state_of(hass, "network_rate_band") == "Day"
    assert state_of(hass, "supplier_rate_band") == "All day"
    assert float(state_of(hass, "network_import_price")) == 0.3
    assert float(state_of(hass, "supplier_import_price")) == 0.1
    network = hass.states.get("sensor.electricity_tariff_network_import_price")
    supply = hass.states.get("sensor.electricity_tariff_supplier_import_price")
    assert network is not None and supply is not None
    assert network.attributes["next_band"] == "Night"
    assert network.attributes["next_start"] == "2026-11-14T23:00:00+00:00"
    assert network.attributes["cheapest"] is False
    assert supply.attributes["cheapest"] is True
    assert supply.attributes["next_start"] is None


async def test_a_home_on_one_plan_has_no_sensors_for_two(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, use_store: Callable[..., Path]
) -> None:
    freezer.move_to(NOON)
    await setup_fuel(hass)

    assert hass.states.get("sensor.electricity_tariff_network_rate_band") is None
