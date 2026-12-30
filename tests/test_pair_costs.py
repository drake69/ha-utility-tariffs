"""What a home on a network plan and a supply plan is told, where one plan alone would mislead."""

from __future__ import annotations

from collections.abc import Callable
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.components.recorder import get_instance
from homeassistant.components.recorder.statistics import statistics_during_period
from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.components.recorder.common import (
    async_wait_recording_done,
)
from utility_tariffs_lib.tariff import PriceStep
from utility_tariffs_lib.tariffstore import folder_reader

from custom_components.utility_tariffs.const import CHEAP_BELOW_AVERAGE, CONF_IMPORT_ENERGY
from custom_components.utility_tariffs.cost_statistics import PAIRED, statistic_id
from custom_components.utility_tariffs.pair_bands import bands_now
from custom_components.utility_tariffs.tier import add_steps
from tests.support.building import build_store
from tests.support.fixtures import country, tariff, write_store
from tests.support.fuel import DATA, NOON, coordinator_of, setup_fuel, state_of
from tests.support.meters import METER, book_import, pass_minute, set_meter

PAIR = {
    **DATA, "provider": "grid", "tariff": "net",
    "supply_provider": "sup", "supply_tariff": "energy", "supply_area": "all",
}
NETWORK = tariff(name="Network", provider="Grid Co", component="network")  # 0.30, 0.15 at night
# The first 10 kWh of a month at 0.10 and the rest at 0.15.
TIERS = {"total": {"kind": "sum", "of": {
    "energy": {"kind": "tiered_energy", "limits": "month", "blocks": {
        "first": {"from_kwh": "0", "upto_kwh": "10", "price": "0.1"},
        "rest": {"from_kwh": "10", "price": "0.15"}}},
    "standing": {"kind": "per_day"},
}}}
STEPPED = tariff(
    name="Network", provider="Grid Co", component="network", bands=[{"name": "All day"}],
    areas={"urban": {"label": "Urban", "standing": "1", "rates": {"All day": "0.1"}}}, bill=TIERS,
)
MIDNIGHT = datetime(2026, 11, 13, tzinfo=timezone.utc)  # Dublin is on UTC in November


def _supply(price: str = "0.1", **changes: Any) -> dict[str, Any]:
    return tariff(**{
        "name": "Energy", "provider": "Supply Co", "component": "supply",
        "bands": [{"name": "All day"}],
        "areas": {"all": {"standing": "0.24", "rates": {"All day": price}}}, **changes,
    })


# Cheap at midday, when the network is dear: neither plan's own cheapest hours are the cheapest.
MIDDAY = _supply(
    bands=[{"name": "Rest"}, {"name": "Midday", "hours": "10:00-14:00"}],
    areas={"all": {"standing": "0.24", "rates": {"Rest": "0.3", "Midday": "0.02"}}},
)


@pytest.fixture(autouse=True)
def _enable_custom_integrations(recorder_mock: object, enable_custom_integrations: None) -> None:
    """Start the recorder before `hass`."""


@pytest.fixture
def follow(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, use_store: Callable[..., Path],
    tmp_path: Path,
) -> Callable[..., Any]:
    """Follow a network plan and the supply plans given, one file for each revision."""

    async def start(
        *supply: dict[str, Any], network: dict[str, Any] = NETWORK,
        block: dict[str, Any] | None = None, **options: Any,
    ) -> Any:
        folder = write_store(tmp_path / "pair", {
            "grid/net/1.json": network,
            **{f"sup/energy/{n}.json": doc for n, doc in enumerate(supply, start=1)},
        }, block)
        build_store(folder)
        use_store(folder_reader(folder))
        freezer.move_to(NOON)
        set_meter(hass, METER, 100.0)
        return await setup_fuel(hass, PAIR, options={CONF_IMPORT_ENERGY: METER, **options})

    return start


async def _hours(hass: HomeAssistant, coordinator: Any) -> dict[int, float]:
    """The cost of each hour of 13 November, from the saved running totals."""
    await async_wait_recording_done(hass)
    wanted = statistic_id(coordinator.fuel.store_key, "import")
    found = await get_instance(hass).async_add_executor_job(
        statistics_during_period, hass, MIDNIGHT, MIDNIGHT + timedelta(days=1), {wanted}, "hour",
        None, {"sum"},
    )
    totals = {datetime.fromtimestamp(r["start"], timezone.utc).hour: r["sum"] for r in found[wanted]}
    return {hour: total - totals.get(hour - 1, 0.0) for hour, total in totals.items()}


async def test_the_hourly_costs_hold_the_energy_price_of_both_plans(
    hass: HomeAssistant, follow: Callable[..., Any]
) -> None:
    coordinator = coordinator_of(await follow(_supply()))
    book_import(coordinator.accountant, 1.0, 2, day=13)
    book_import(coordinator.accountant, 2.0, 10, day=13)

    await coordinator.cost_stats.async_rebuild()

    cost = await _hours(hass, coordinator)
    standing = 1.24 / 24
    assert cost[2] == pytest.approx(0.15 + 0.1 + standing)
    assert cost[10] == pytest.approx(2 * (0.3 + 0.1) + standing)


async def test_the_steps_of_one_plan_are_added_to_the_price_of_the_other(
    hass: HomeAssistant, follow: Callable[..., Any]
) -> None:
    coordinator = coordinator_of(await follow(MIDDAY, network=STEPPED))
    book_import(coordinator.accountant, 8.0, 9, day=13)
    book_import(coordinator.accountant, 6.0, 10, day=13)

    await coordinator.cost_stats.async_rebuild()

    cost = await _hours(hass, coordinator)
    standing = 1.24 / 24
    assert cost[9] == pytest.approx(8 * (0.1 + 0.3) + standing)
    assert cost[10] == pytest.approx(2 * (0.1 + 0.02) + 4 * (0.15 + 0.02) + standing)


async def test_totals_saved_with_the_network_plan_alone_are_written_again(
    hass: HomeAssistant, follow: Callable[..., Any]
) -> None:
    coordinator = coordinator_of(await follow(_supply()))
    stats = coordinator.cost_stats
    book_import(coordinator.accountant, 1.0, 2, day=10)
    await stats._store.async_save({"day": "2026-11-13", "import": 5.0, "export": 0.0})

    first = await stats.async_refresh()
    second = await stats.async_refresh()

    assert first.first_day == date(2026, 11, 10)
    assert (await stats._store.async_load())[PAIRED] is True
    assert second.first_day != first.first_day  # from then on only the last days


async def test_days_before_the_supply_plan_has_prices_are_left_out(
    hass: HomeAssistant, follow: Callable[..., Any]
) -> None:
    coordinator = coordinator_of(await follow(_supply(effective_from="2026-11-12")))
    book_import(coordinator.accountant, 1.0, 2, day=5)
    book_import(coordinator.accountant, 1.0, 2, day=13)

    written = await coordinator.cost_stats.async_rebuild()

    assert written.first_day == date(2026, 11, 12)
    assert (await _hours(hass, coordinator))[2] == pytest.approx(0.25 + 1.24 / 24)


async def test_the_import_price_follows_the_step_reached_and_adds_the_supply_price(
    hass: HomeAssistant, follow: Callable[..., Any]
) -> None:
    coordinator = coordinator_of(await follow(_supply("0.2"), network=STEPPED))
    book_import(coordinator.accountant, 4.0, 9)
    coordinator.async_update_listeners()
    before = hass.states.get("sensor.electricity_tariff_import_price")
    book_import(coordinator.accountant, 8.0, 10)
    coordinator.async_update_listeners()
    after = hass.states.get("sensor.electricity_tariff_import_price")

    assert before is not None and after is not None
    assert float(before.state) == pytest.approx(0.3)
    assert before.attributes["tier_kwh_left"] == pytest.approx(6)
    assert before.attributes["next_tier_price"] == pytest.approx(0.35)
    assert float(after.state) == pytest.approx(0.35)
    assert after.attributes["tier"] == 2


@pytest.mark.parametrize(
    ("options", "cheap"),
    [({}, 1.0), ({"cheap_rule": CHEAP_BELOW_AVERAGE}, 3.0)],
    ids=["the cheapest hours", "at or below the average"],
)
async def test_cheap_hours_are_judged_by_the_two_prices_added(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, follow: Callable[..., Any],
    options: dict[str, Any], cheap: float,
) -> None:
    # Night 0.45, midday 0.32 and the rest of the day 0.60, 0.50 on average.
    coordinator = coordinator_of(await follow(MIDDAY, **options))
    book_import(coordinator.accountant, 2.0, 2)
    book_import(coordinator.accountant, 1.0, 10)
    book_import(coordinator.accountant, 1.0, 9)
    await pass_minute(hass, freezer)

    state = hass.states.get("sensor.electricity_tariff_cheap_electricity_used_today")

    assert state is not None
    assert state.attributes["cheap_kwh"] == cheap
    assert state.attributes["imported_kwh"] == 4.0


async def test_only_bands_that_meet_are_listed(
    hass: HomeAssistant, follow: Callable[..., Any]
) -> None:
    data = coordinator_of(await follow(MIDDAY)).data

    bands = bands_now(data, date(2026, 11, 14))

    assert bands.prices == {
        "Night | Rest": Decimal("0.45"), "Day | Rest": Decimal("0.6"),
        "Day | Midday": Decimal("0.32"),
    }  # the network night and the supply midday are never in force together
    assert bands.band_of(MIDNIGHT.replace(hour=11)) == "Day | Midday"


async def test_the_history_lists_a_change_of_either_plan(
    hass: HomeAssistant, follow: Callable[..., Any]
) -> None:
    await follow(
        _supply("0.1", effective_to="2026-11-09"), _supply("0.12", effective_from="2026-11-10")
    )

    state = hass.states.get("sensor.electricity_tariff_tariff_price_changes")

    assert state is not None
    assert state.state == "1"
    assert state.attributes["revisions"] == [
        {"from": "2026-11-01", "import_prices": {"Day": 0.4, "Night": 0.25},
         "standing_charge": 1.24},
        {"from": "2026-11-10", "import_prices": {"Day": 0.42, "Night": 0.27},
         "standing_charge": 1.24},
    ]
    assert {row["what"] for row in state.attributes["changes"]} == {"Day", "Night"}


async def test_a_corrected_supply_plan_writes_the_added_prices_again(
    hass: HomeAssistant, follow: Callable[..., Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    coordinator = coordinator_of(await follow(_supply()))
    rebuilder = coordinator.rebuilder
    await rebuilder.async_check()
    real = coordinator.access.async_revision_rows

    async def corrected(country: str, provider: str, tariff: str) -> dict[str, dict[str, Any]]:
        rows = await real(country, provider, tariff)
        if provider != "sup":
            return rows
        return {number: {**row, "checksum": "sha256:other"} for number, row in rows.items()}

    monkeypatch.setattr(coordinator.access, "async_revision_rows", corrected)
    rebuilt: list[date] = []
    monkeypatch.setattr(rebuilder, "async_rebuild", _noted(rebuilt))
    await rebuilder.async_check()
    await rebuilder.async_check()  # seen now, so not again

    assert rebuilt == [date(2026, 11, 1)]
    slots = await rebuilder._slots(
        date(2026, 11, 13), (MIDNIGHT, MIDNIGHT + timedelta(days=1))
    )
    assert {slot.import_price for slot in slots} == {Decimal("0.25"), Decimal("0.4")}


def _noted(days: list[date]) -> Callable[[date], Any]:
    async def rebuild(first_day: date) -> None:
        days.append(first_day)

    return rebuild


async def test_a_pair_is_a_whole_bill_where_the_store_says_so(
    hass: HomeAssistant, follow: Callable[..., Any]
) -> None:
    partial = {
        **country(), "availability": "partial", "reason": "A bill needs one of each.",
        "complete_bill": "paired",
    }
    await follow(_supply(), block=partial)

    state = hass.states.get("sensor.electricity_tariff_tariff_summary")

    assert state is not None
    assert state.attributes["whole_bill"] is True
    assert state.attributes["import_prices"] == {"Day": 0.4, "Night": 0.25}
    assert state_of(hass, "tariff_summary") == "Network (Urban)"


def test_two_step_tables_make_one() -> None:
    def steps(*rows: tuple[str, str]) -> tuple[PriceStep, ...]:
        return tuple(PriceStep(Decimal(start), Decimal(price)) for start, price in rows)

    added = add_steps([steps(("0", "0.1"), ("10", "0.2")), steps(("0", "0.3"), ("25", "0.4"))])

    assert added == steps(("0", "0.4"), ("10", "0.5"), ("25", "0.6"))
