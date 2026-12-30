"""The forecast of a day class: an estimate, off until turned on, and never of an announced day."""

from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path
from typing import Any

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import async_fire_time_changed
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMocker
from utility_tariffs_lib.tariffstore import AsyncMemoryCache, AsyncStore, folder_reader

from custom_components.utility_tariffs import coordinator
from custom_components.utility_tariffs.day_class_forecast import SOURCES, chances_in
from custom_components.utility_tariffs.helper.store_access import TariffStoreAccess
from tests.helpers import async_reader
from tests.support.building import build_store
from tests.support.fixtures import country, tariff, write_store
from tests.support.fuel import DATA, NOON, setup_fuel

TEMPO = SOURCES["tempo"]


def _row(day: str, blue: float, white: float, red: float) -> dict[str, Any]:
    return {"date": day, "tempo_color": "?", "probability_bleu": blue,
            "probability_blanc": white, "probability_rouge": red}


ROWS = [_row("2026-11-14", 0, 0, 1), _row("2026-11-15", 0.1, 0.7, 0.2),
        _row("2026-11-16", 0.34, 0.23, 0.43), _row("2026-11-17", 0.9, 0.1, 0)]


@pytest.fixture(autouse=True)
def _custom_integrations(enable_custom_integrations: None) -> None:
    """Let Home Assistant load this integration."""


async def _follow(
    hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
    names: tuple[str, str] = ("tempo", "2026-11-14"),
) -> str | None:
    """Follow a plan with red and white days, and give the forecast's entity id."""
    calendar, announced = names
    bands = [{"name": "Blue"}, *(
        {"name": name.title(), "hours": "00:00-23:59", "events": f"{calendar}-{name}"}
        for name in ("red", "white")
    )]
    rates = {"Blue": "0.20", "Red": "0.70", "White": "0.30"}
    events = {
        f"{calendar}-{name}": {
            "source": "https://example.test/", "from": "2026-11-01", "to": announced, "periods": []
        }
        for name in ("red", "white")
    }
    folder = write_store(
        tmp_path,
        {"p/days/1.json": tariff(bands=bands, areas={"all": {"standing": "1", "rates": rates}})},
        block={**country(), "events": events},
    )
    build_store(folder)
    access = TariffStoreAccess(
        hass, AsyncStore(async_reader(folder_reader(folder)), AsyncMemoryCache())
    )
    monkeypatch.setattr(coordinator, "store_access", lambda _hass, _service="electricity": access)
    entry = await setup_fuel(
        hass, {**DATA, "tariff": "days", "area": "all", "name": "Days"}
    )
    registry = er.async_get(hass)
    for row in er.async_entries_for_config_entry(registry, entry.entry_id):
        if row.unique_id.endswith("_day_class_forecast"):
            assert row.disabled_by is er.RegistryEntryDisabler.INTEGRATION
            registry.async_update_entity(row.entity_id, disabled_by=None)
            await hass.config_entries.async_reload(entry.entry_id)
            await hass.async_block_till_done(wait_background_tasks=True)
            return row.entity_id
    return None


async def _pass(hass: HomeAssistant, freezer: FrozenDateTimeFactory, time: timedelta) -> None:
    freezer.tick(time)
    async_fire_time_changed(hass)
    await hass.async_block_till_done(wait_background_tasks=True)


async def test_it_starts_with_the_first_day_not_announced(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path, aioclient_mock: AiohttpClientMocker,
) -> None:
    aioclient_mock.get(TEMPO.url, json=ROWS)
    freezer.move_to(NOON)

    state = hass.states.get(await _follow(hass, monkeypatch, tmp_path) or "")

    assert state is not None
    assert (state.state, state.attributes["date"]) == ("white", "2026-11-15")
    assert [day["class"] for day in state.attributes["days"]] == ["white", "red", "standard"]
    assert state.attributes["days"][1]["chances"] == {"standard": 34, "white": 23, "red": 43}
    assert "CC BY 4.0" in state.attributes["attribution"]


async def test_an_announced_tomorrow_is_left_out(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path, aioclient_mock: AiohttpClientMocker,
) -> None:
    aioclient_mock.get(TEMPO.url, json=ROWS)
    freezer.move_to(NOON)

    state = hass.states.get(
        await _follow(hass, monkeypatch, tmp_path, ("tempo", "2026-11-15")) or ""
    )

    assert state is not None
    assert (state.state, state.attributes["date"]) == ("red", "2026-11-16")


async def test_what_was_read_stands_when_the_file_cannot_be_read(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path, aioclient_mock: AiohttpClientMocker,
) -> None:
    aioclient_mock.get(TEMPO.url, json=ROWS)
    freezer.move_to(NOON)
    entity_id = await _follow(hass, monkeypatch, tmp_path) or ""
    await _pass(hass, freezer, timedelta(minutes=1))  # it loads again once a sensor is turned on

    for broken in ({"status": 500}, {"text": "<html>"}, {"json": [{"date": "2026-11-15"}]}):
        aioclient_mock.clear_requests()
        aioclient_mock.get(TEMPO.url, **broken)
        await _pass(hass, freezer, timedelta(hours=3, minutes=1))
        assert aioclient_mock.call_count == 1

    state = hass.states.get(entity_id)
    assert state is not None and state.state == "white"


async def test_nothing_is_known_before_it_is_read(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path, aioclient_mock: AiohttpClientMocker,
) -> None:
    aioclient_mock.get(TEMPO.url, status=503)
    freezer.move_to(NOON)

    state = hass.states.get(await _follow(hass, monkeypatch, tmp_path) or "")

    assert state is not None and state.state == "unknown"
    assert "days" not in state.attributes


async def test_a_calendar_no_one_forecasts_has_no_forecast_and_reads_nothing(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path, aioclient_mock: AiohttpClientMocker,
) -> None:
    freezer.move_to(NOON)

    assert await _follow(hass, monkeypatch, tmp_path, ("colour", "2026-11-14")) is None
    assert aioclient_mock.call_count == 0


def test_a_chance_over_one_is_refused() -> None:
    with pytest.raises(ValueError, match="between 0 and 1"):
        chances_in([_row("2026-11-15", 34, 23, 43)], TEMPO)


def test_the_days_are_put_in_order() -> None:
    found = chances_in(ROWS[::-1], TEMPO)

    assert [day.day for day in found] == [date(2026, 11, day) for day in (14, 15, 16, 17)]
