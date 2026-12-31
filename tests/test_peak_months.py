"""A charge on the average of the last months' peaks, the peak sensors and the meter's own peak."""

from __future__ import annotations

from collections.abc import Callable
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.core import HomeAssistant, State
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry
from utility_tariffs_lib.tariff import SlotEnergy
from utility_tariffs_lib.tariffstore import folder_reader

from custom_components.utility_tariffs.const import CONF_IMPORT_ENERGY, CONF_PEAK_METER
from custom_components.utility_tariffs.device_peak import together_at_peak
from custom_components.utility_tariffs.peak_meter import month_of
from tests.options_support import configure, open_menu
from tests.support.fuel import DATA, NOON, coordinator_of, options_of, setup_fuel
from tests.support.meters import METER, book_import, pass_minute, set_meter
from tests.support.peaks import average_peak_store

WARNING = "binary_sensor.electricity_tariff_peak_demand_warning"
PERIOD = "sensor.electricity_tariff_peak_demand_this_bill_period"
TODAY = "sensor.electricity_tariff_peak_demand_today"
MONTH = "sensor.electricity_tariff_peak_demand_this_month"
METER_PEAK = "sensor.meter_peak"
NOVEMBER = date(2026, 11, 1)


@pytest.fixture
def follow(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, use_store: Callable[..., Path],
    tmp_path: Path,
) -> Callable[..., Any]:
    """Follow a plan charging 12 a kW on the average of 12 months, each at least 2.5 kW."""
    freezer.move_to(NOON)

    async def _follow(tariff: str = "peaky", **options: Any) -> MockConfigEntry:
        use_store(folder_reader(average_peak_store(tmp_path / "peak")))
        set_meter(hass, METER, 100.0)
        plan = {**DATA, "tariff": tariff, "area": "all"}
        return await setup_fuel(hass, plan, options={CONF_IMPORT_ENERGY: METER, **options})

    return _follow


def _state(hass: HomeAssistant, entity_id: str) -> State:
    state = hass.states.get(entity_id)
    assert state is not None, entity_id
    return state


def _book_october(entry: MockConfigEntry, kwh: float) -> None:
    start = datetime(2026, 10, 20, 18, tzinfo=timezone.utc)
    coordinator_of(entry).accountant.store.record(
        SlotEnergy(flows={"import": kwh}), start, start + timedelta(minutes=30)
    )


def _show_peak(hass: HomeAssistant, value: object, unit: str = "kW") -> None:
    hass.states.async_set(METER_PEAK, str(value), {"unit_of_measurement": unit})


def _peaks(entry: MockConfigEntry) -> dict[date, Decimal]:
    return dict(coordinator_of(entry).data.month_peaks)


async def test_the_charge_stands_at_the_average_of_the_months(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, follow: Callable[..., Any]
) -> None:
    entry = await follow()
    _book_october(entry, 3)  # 6 kW
    book_import(coordinator_of(entry).accountant, 0.5, 18, day=10)  # 1 kW, counted as 2.5

    await pass_minute(hass, freezer)

    state = _state(hass, PERIOD)
    assert float(state.state) == 4.25
    assert state.attributes["peaks_kw"] == [6.0, 2.5]


async def test_the_warning_counts_what_a_peak_adds_to_later_bills(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, follow: Callable[..., Any]
) -> None:
    entry = await follow()
    _book_october(entry, 3)

    for minute in range(1, 4):  # 6 kW
        set_meter(hass, METER, round(100 + minute / 10, 6))
        await pass_minute(hass, freezer)

    shown = _state(hass, WARNING).attributes
    assert _state(hass, WARNING).state == "on"
    # 3.5 kW above the minimum. Two months are held, so this bill carries half of it.
    assert shown["extra_cost_this_bill"] == pytest.approx(21, abs=0.5)
    assert shown["extra_cost"] > 2 * shown["extra_cost_this_bill"]


async def test_the_peaks_of_today_and_of_the_month_say_when_they_were(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, follow: Callable[..., Any]
) -> None:
    entry = await follow()
    book_import(coordinator_of(entry).accountant, 1.5, 18, day=10)
    book_import(coordinator_of(entry).accountant, 0.75, 8)

    await pass_minute(hass, freezer)

    today, month = _state(hass, TODAY), _state(hass, MONTH)
    assert float(today.state) == 1.5
    assert today.attributes["energy_kwh"] == 0.75
    assert today.attributes["start"] == "2026-11-14T08:00:00+00:00"
    assert today.attributes["end"] == "2026-11-14T08:30:00+00:00"
    assert float(month.state) == month.attributes["recorded_kw"] == 3.0
    assert month.attributes["start"] == "2026-11-10T18:00:00+00:00"
    assert "meter_kw" not in month.attributes


async def test_the_day_starts_again_at_midnight(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, follow: Callable[..., Any]
) -> None:
    entry = await follow()
    book_import(coordinator_of(entry).accountant, 1.5, 10)
    freezer.move_to("2026-11-15 00:00:30+00:00")

    await pass_minute(hass, freezer)

    assert _state(hass, TODAY).state in ("unknown", "0.0")
    assert _state(hass, TODAY).attributes["start"] is None
    assert float(_state(hass, MONTH).state) == 3.0


async def test_the_meters_own_peak_sets_the_charge(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, follow: Callable[..., Any]
) -> None:
    _show_peak(hass, 4500, "W")
    entry = await follow(**{CONF_PEAK_METER: METER_PEAK})
    book_import(coordinator_of(entry).accountant, 1.5, 18, day=10)

    await pass_minute(hass, freezer)

    assert _peaks(entry) == {NOVEMBER: Decimal("4.5")}
    month = _state(hass, MONTH)
    assert (float(month.state), month.attributes["recorded_kw"]) == (4.5, 3.0)
    assert month.attributes["meter_kw"] == 4.5
    assert float(_state(hass, PERIOD).state) == 4.5
    bill = _state(hass, "sensor.electricity_tariff_bill_so_far")
    assert float(bill.state) == pytest.approx(12 * 4.5 + 1.5 * 0.25, abs=1.5)

    _show_peak(hass, 5.25)
    await pass_minute(hass, freezer)

    assert float(_state(hass, MONTH).state) == 5.25
    assert float(_state(hass, "sensor.electricity_tariff_bill_so_far").state) == pytest.approx(
        float(bill.state) + 9, abs=0.01
    )


async def test_the_old_peak_is_not_taken_for_the_new_month(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, follow: Callable[..., Any]
) -> None:
    _show_peak(hass, 6)
    entry = await follow(**{CONF_PEAK_METER: METER_PEAK})

    freezer.move_to("2026-12-01 00:00:10+00:00")
    hass.states.async_set(METER_PEAK, "6", {"unit_of_measurement": "kW"}, force_update=True)
    await pass_minute(hass, freezer)
    freezer.move_to("2026-12-01 01:30:00+00:00")  # the meter has said nothing since
    await pass_minute(hass, freezer)
    assert _peaks(entry) == {NOVEMBER: Decimal("6.0")}

    _show_peak(hass, 1.2)
    await pass_minute(hass, freezer)
    assert _peaks(entry) == {NOVEMBER: Decimal("6.0"), date(2026, 12, 1): Decimal("1.2")}


@pytest.mark.parametrize(
    ("value", "unit"),
    [("unavailable", "kW"), ("nan", "kW"), ("0", "kW"), ("500", "kW"), ("3", "kWh")],
)
async def test_a_reading_that_is_no_peak_is_left_out(
    hass: HomeAssistant, follow: Callable[..., Any], value: str, unit: str
) -> None:
    _show_peak(hass, value, unit)
    entry = await follow(**{CONF_PEAK_METER: METER_PEAK})

    assert _peaks(entry) == {}


async def test_the_peaks_outlast_a_restart_and_not_another_sensor(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, follow: Callable[..., Any]
) -> None:
    _show_peak(hass, 6)
    entry = await follow(**{CONF_PEAK_METER: METER_PEAK})
    hass.states.async_remove(METER_PEAK)

    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert _peaks(entry) == {NOVEMBER: Decimal("6.0")}

    await configure(hass, entry.entry_id, meters={
        CONF_IMPORT_ENERGY: METER, CONF_PEAK_METER: "sensor.other_peak",
    })
    await hass.async_block_till_done()
    assert options_of(entry)[CONF_PEAK_METER] == "sensor.other_peak"
    assert _peaks(entry) == {}


async def _meter_fields(hass: HomeAssistant, entry: MockConfigEntry) -> dict[str, Any]:
    """Each field of the meters page with what it suggests."""
    flow = await open_menu(hass, entry.entry_id)
    page = await hass.config_entries.options.async_configure(
        flow["flow_id"], {"next_step_id": "meters"}
    )
    return {
        str(key): (key.description or {}).get("suggested_value")
        for key in page["data_schema"].schema
    }


async def test_the_meters_page_suggests_the_known_sensor(
    hass: HomeAssistant, follow: Callable[..., Any]
) -> None:
    known = er.async_get(hass).async_get_or_create(
        "sensor", "dsmr", "1", translation_key="maximum_demand_current_month"
    )

    fields = await _meter_fields(hass, await follow())

    assert fields[CONF_PEAK_METER] == known.entity_id


async def test_a_plan_on_one_months_peak_does_not_ask_for_it(
    hass: HomeAssistant, follow: Callable[..., Any]
) -> None:
    assert CONF_PEAK_METER not in await _meter_fields(hass, await follow("month"))


def test_the_first_hour_of_a_month_counts_for_no_month() -> None:
    assert month_of(datetime(2026, 12, 1, 0, 59, tzinfo=timezone.utc), timezone.utc) is None
    assert month_of(datetime(2026, 12, 1, 1, tzinfo=timezone.utc), timezone.utc) == date(2026, 12, 1)


async def test_two_big_devices_at_the_months_peak_are_named(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, follow: Callable[..., Any]
) -> None:
    """The recorded half hour is named, though the charge stands at the minimum."""
    entry = await follow()
    book_import(coordinator_of(entry).accountant, 1.0, 18, day=10)
    await pass_minute(hass, freezer)
    hour = datetime(2026, 11, 10, 18, tzinfo=timezone.utc)

    tips = together_at_peak(coordinator_of(entry), {"oven": {hour: 0.9}, "heater": {hour: 0.6}})

    assert list(tips) == ["oven"]
    assert tips["oven"].detail == {"kw": 2.0, "when": hour.isoformat(), "other": "heater"}
