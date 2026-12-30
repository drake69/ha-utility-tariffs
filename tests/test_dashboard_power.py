"""The picture on the bundled dashboard: the power of the home, live and as today is played back.

The script's own functions run under node with made-up meters. What is drawn is checked in a browser.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.setup import async_setup_component

from custom_components.utility_tariffs.strategy import (
    BOARD_FILE,
    DEVICES_FILE,
    POWER_FILE,
    POWER_PATH,
    TILE_FILE,
    USES_FILE,
)
from tests.support.fuel import setup_fuel

NODE = shutil.which("node")

HARNESS = """
globalThis.HTMLElement = class {};
const [, , tileFile, powerFile, boardFile] = process.argv;
const { story, store } = await import(tileFile);
const { PAGE_ICONS, balance, dayOf, levelsOf, lightAt, midnightOf, moment, momentsOf, powerPicture, powerSteps, record, runs, sunHours } = await import(powerFile);
const { TariffDashboard } = await import(boardFile);
const HOUR = 3600000, STEP = 300000, now = Date.parse("2026-03-10T15:02:00Z"), first = Date.parse("2026-03-10T00:00:00Z");
Date.now = () => now;
const r2 = (v) => (typeof v === "number" ? Math.round(v * 100) / 100 : v);
const round = (o) => Object.fromEntries(Object.entries(o).map(([k, v]) => [k, r2(v)]));
const rows = (list, from = first) => list.map((change, i) => ({ start: from + i * STEP, change })).filter((row) => row.change !== undefined);
const steps = (list) => powerSteps(rows(list), first, list.length).map(r2);

const out = {};
// 0.25 kWh in 5 minutes is 3 kW. A fine meter's tick is far smaller than any reading.
out.fine = steps([0.0001, 0.25, 0.25, 0, 0.125]);
// Counts in tenths: 0.3 kW moves it once in four steps.
out.tenths = steps([0.1, 0.1, 0, 0, 0, 0.1, 0.1, 0.1]);
// Reports every half hour.
out.slow = steps([0.6, 0, 0, 0, 0, 0, 1.2, 0, 0, 0, 0, 0, 0.6]);
// Home Assistant was off for two steps, and the third holds what they used.
out.off = steps([0.0001, 0.25, undefined, undefined, 0.75]);
out.none = steps([0, 0, 0]);

const base = { user: { is_admin: true }, config: { time_zone: "UTC" }, locale: { language: "en", time_format: "24" } };
const sun = { state: "above_horizon", attributes: { next_rising: "2026-03-11T06:40:00Z", next_setting: "2026-03-10T18:20:00Z" } };
const states = { "sensor.rate": { state: "0.6", attributes: { import_power_kw: 2, export_power_kw: 0 } }, "sensor.soc": { state: "62", attributes: {} }, "sun.sun": sun };
const slot = (from, to, price) => ({ start: new Date(first + from * HOUR).toISOString(), end: new Date(first + to * HOUR).toISOString(), price, export_price: 0.1, band: price > 0.2 ? "Day" : "Night", level: "mid" });
const tile = {
  key: "e", service: "electricity", title: "A plan", currency: "EUR", price_unit: "EUR/kWh", entities: { cost_rate: "sensor.rate" }, battery_soc: "sensor.soc",
  meters: { import: "m", export: "x", house: "h", battery_discharge: "d", battery_charge: "c" }, statistics: { import: "i", export: "o" }, dynamic: false, out_of_date: null,
  prices: [slot(0, 8, 0.1), slot(8, 24, 0.3)], powers: { import: 2, export: 0, house: 1, battery_charge: 3, battery_discharge: 0 }, cost_today: 5, best_times: [],
};
const hours = Array.from({ length: 15 }, (_, h) => ({ start: first + h * HOUR, change: 0.6 }));
store.hours = { i: hours };
// Night: the grid fills the battery at 3 kW. Morning: the battery runs the home. Midday: solar does, fills it and sells.
const at = (hour) => hour * 12, count = 15 * 12, flat = (from, to, kw) => Array.from({ length: count }, (_, i) => (i >= at(from) && i < at(to) ? kw / 12 : i ? 0 : 0.0001));
const add = (...lists) => rows(lists[0].map((_, i) => lists.reduce((a, list) => a + list[i], 0)));
const used = {
  m: add(flat(0, 7, 0.4), flat(2, 5, 3)), x: add(flat(11, 14, 1)), h: add(flat(0, 15, 0.4)), d: add(flat(7, 10, 0.4)), c: add(flat(2, 5, 3), flat(10, 14, 1.5)),
};
const levels = [{ s: "8", lu: (first - HOUR) / 1000 }, { s: "unavailable", lu: (first + HOUR) / 1000 }, { s: "50", lu: (first + 3.5 * HOUR) / 1000 }, { s: "95", lu: (first + 5 * HOUR) / 1000 }, { s: "60", lc: (first + 10 * HOUR) / 1000 }];
const day = dayOf(tile, used, levelsOf(levels), first, "2026-03-10");
const told = (h, more = {}, record = day, over = {}) => {
  const hass = { ...base, states: { ...states, ...over } }, one = { ...tile, ...more };
  const st = moment(story(one, hass, h === null ? null : first + h * HOUR), hass, record);
  return { lead: st.lead, big: st.big, flow: st.flow.long, runs: st.runs ?? null, spent: r2(st.spent), charge: st.charge, power: st.power && round(st.power), light: st.light, picture: powerPicture(st, false) };
};
out.live = told(null);
out.at = Object.fromEntries([1, 3.25, 4, 8.5, 12, 14.5].map((h) => [h, told(h)]));
out.hourly = told(9, {}, null);
out.unpriced = told(4, { prices: [slot(8, 24, 0.3)] });
out.importOnly = told(null, { meters: { import: "m" }, powers: { import: 2 }, battery_soc: null });
out.noMeter = told(null, { meters: {}, powers: null, battery_soc: null });
out.old = told(null, { out_of_date: "2026-01-01" });
out.noCharge = balance({ import: 1, house: 2, battery_discharge: 0 }, true);
out.quiet = runs({ grid: 0, battery: 0, home: 0, solar: 0 });
out.nothing = dayOf(tile, {}, [], first, "2026-03-10");
const hass = { ...base, states };
out.stops = [momentsOf(hass, day).length, momentsOf(hass, null).length];

const { Voice } = await import(tileFile);
const zone = (time_zone) => new Voice({ ...base, config: { time_zone } }, tile);
const start = (time_zone, iso) => new Date(midnightOf(zone(time_zone), Date.parse(iso))).toISOString();
out.midnights = [start("Europe/Dublin", "2026-03-29T12:07:31Z"), start("Europe/Dublin", "2026-10-25T12:07:31Z"), start("Australia/Sydney", "2026-07-01T01:00:00Z"), start("Europe/Dublin", "2026-01-05T09:30:00Z")];
const suns = (state, attributes) => sunHours({ states: { "sun.sun": { state, attributes } } }, zone("UTC"), now);
const far = { next_rising: "2026-05-01T06:00:00Z", next_setting: "2026-06-01T06:00:00Z" };
out.light = [lightAt(sunHours(hass, zone("UTC"), now), 12), lightAt(sunHours(hass, zone("UTC"), now), 6.5), lightAt(sunHours(hass, zone("UTC"), now), 2), lightAt(suns("above_horizon", far), 1), lightAt(suns("below_horizon", far), 12), lightAt(sunHours({ states: {} }, zone("UTC"), now), 12)];
out.icons = Object.keys(PAGE_ICONS);

// The card asks once, keeps the day, and drops it when the date has changed.
const asked = [];
const callWS = async (message) => { asked.push(message); return message.type.startsWith("history") ? { "sensor.soc": levels } : used; };
await record.refresh({ ...hass, callWS }, tile);
await record.refresh({ ...hass, callWS }, tile);
out.asked = asked;
out.kept = record.of(tile, zone("UTC"))?.stops.length ?? null;
out.tomorrow = record.of(tile, zone("UTC"), now + 24 * HOUR);
await record.refresh({ ...hass, callWS }, { ...tile, key: "gas", service: "gas" });
out.gas = asked.length;

// Play runs from the start to now, a step at a time, and can be stopped and taken up again.
store.tiles = [tile];
let tick = null, wait = null;
globalThis.setInterval = (run, ms) => { tick = run; wait = ms; return 1; };
globalThis.clearInterval = () => { tick = null; };
const element = new TariffDashboard(), seen = [];
Object.assign(element, { config: { tariff: "e", page: "overview" }, page: "overview", _hass: hass, draw() { seen.push(this.at); } });
element.play();
for (let i = 0; i < 20; i += 1) tick();
element.play();
const paused = element.at;
element.play();
const resumed = element.at;
let turns = 0;
while (tick && turns < 1000) { tick(); turns += 1; }
out.play = { wait, start: seen[0] - first, paused: (paused - first) / STEP, resumed: (resumed - first) / STEP, turns, end: element.at };
console.log(JSON.stringify(out));
"""


@pytest.fixture(scope="module")
def told(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Any]:
    """What the picture says for a made-up day, from the script itself."""
    if NODE is None:
        pytest.skip("node is not installed")
    folder = tmp_path_factory.mktemp("power")
    (folder / "package.json").write_text('{"type": "module"}', encoding="utf-8")
    files = (TILE_FILE, POWER_FILE, BOARD_FILE)
    for file in (*files, DEVICES_FILE, USES_FILE):
        shutil.copy(file, folder / file.name)
    harness = folder / "run.js"
    harness.write_text(HARNESS, encoding="utf-8")
    done = subprocess.run(
        [NODE, str(harness), *(f"./{file.name}" for file in files)],
        capture_output=True, text=True, check=False, cwd=folder,
    )
    assert done.returncode == 0, done.stderr
    found: dict[str, Any] = json.loads(done.stdout.strip().splitlines()[-1])
    return found


async def test_the_picture_script_is_served(
    hass: HomeAssistant, hass_client: Callable[..., Any], use_store: Callable[..., Path]
) -> None:
    assert await async_setup_component(hass, "http", {})
    await setup_fuel(hass)

    script = await (await hass_client()).get(POWER_PATH)

    assert await script.text() == POWER_FILE.read_text(encoding="utf-8")


def test_a_fine_meter_is_read_step_by_step(told: dict[str, Any]) -> None:
    assert told["fine"] == [0, 3, 3, 0, 1.5]
    assert told["none"] == [0, 0, 0]


def test_a_meter_that_counts_in_tenths_is_evened_out(told: dict[str, Any]) -> None:
    assert told["tenths"] == [1.2, 0.9, 0.6, 0.3, 0.3, 0.6, 0.9, 1.2]


def test_a_meter_that_reports_each_half_hour_is_spread_over_it(told: dict[str, Any]) -> None:
    assert told["slow"][1:] == [2.4] * 6 + [1.2] * 6


def test_energy_used_while_home_assistant_was_off_is_spread_over_the_gap(
    told: dict[str, Any],
) -> None:
    assert told["off"] == [0, 3, 3, 3, 3]


def test_the_live_picture_shows_each_power(told: dict[str, Any]) -> None:
    live = told["live"]

    assert live["power"] == {"grid": 2, "battery": 3, "home": 1, "solar": 2}
    assert live["charge"] == 62
    assert live["runs"] == "run_grid_fills"
    for text in ("Grid 2.0 kW", "Solar 2.0 kW", "Home 1.0 kW", "Charging 62% 3.0 kW"):
        assert text in live["picture"]


@pytest.mark.parametrize(
    ("hour", "power", "runs", "charge"),
    [
        ("1", {"grid": 0.4, "battery": 0, "home": 0.4, "solar": 0}, "run_grid", 8),
        ("4", {"grid": 3.4, "battery": 3, "home": 0.4, "solar": 0}, "run_grid_fills", 50),
        ("8.5", {"grid": 0, "battery": -0.4, "home": 0.4, "solar": 0}, "run_battery", 95),
        ("12", {"grid": -1, "battery": 1.5, "home": 0.4, "solar": 2.9}, "run_solar_fills", 60),
        ("14.5", {"grid": 0, "battery": 0, "home": 0.4, "solar": 0.4}, "run_solar", 60),
    ],
)
def test_a_moment_of_the_replay_shows_its_own_power_and_level(
    told: dict[str, Any], hour: str, power: dict[str, float], runs: str, charge: int
) -> None:
    then = told["at"][hour]

    assert then["power"] == power
    assert (then["runs"], then["charge"]) == (runs, charge)


def test_the_cost_of_a_moment_is_its_power_at_its_price(told: dict[str, Any]) -> None:
    night, noon = told["at"]["4"], told["at"]["12"]

    assert night["lead"] == "Electricity at 04:00 was costing you"
    assert night["big"] == "€0.34"
    assert night["flow"] == "Buying 3.4 kW at €0.100 per kWh"
    assert noon["lead"] == "Electricity at 12:00 was earning you"
    assert noon["big"] == "€0.10"
    assert noon["flow"] == "Selling 1.0 kW at €0.100 per kWh"
    assert "To grid 1.0 kW" in noon["picture"]


def test_a_moment_with_no_published_price_shows_its_power(told: dict[str, Any]) -> None:
    unpriced = told["unpriced"]

    assert (unpriced["lead"], unpriced["big"]) == ("Buying from the grid", "3.4 kW")
    assert "€" not in unpriced["flow"]


def test_what_was_spent_grows_through_the_hour(told: dict[str, Any]) -> None:
    spent = {hour: then["spent"] for hour, then in told["at"].items()}

    assert spent["1"] == 0.6
    assert spent["3.25"] == 1.95  # three hours, and a quarter of the fourth
    assert spent["12"] == 7.2


def test_the_battery_is_drawn_as_full_as_it_was(told: dict[str, Any]) -> None:
    assert 'height="4.2"' in told["at"]["1"]["picture"]  # 8% of 52
    assert 'height="49.4"' in told["at"]["8.5"]["picture"]


def test_a_home_with_no_five_minute_record_keeps_the_hourly_replay(told: dict[str, Any]) -> None:
    hourly = told["hourly"]

    assert hourly["lead"] == "08:00 to 09:00 cost you"
    assert hourly["power"] is None
    assert told["nothing"] is None
    assert told["stops"] == [180, 15]


def test_a_part_with_no_meter_is_left_out(told: dict[str, Any]) -> None:
    only = told["importOnly"]
    assert only["power"] == {"grid": 2, "battery": None, "home": None, "solar": None}
    assert only["runs"] is None
    assert "Grid 2.0 kW" in only["picture"]
    for part in ("Solar", "Home", "Battery", 'class="level"'):
        assert part not in only["picture"]
    for name in ("noMeter", "old"):
        assert told[name]["power"] is None
        assert " kW" not in told[name]["picture"]
        assert " W<" not in told[name]["picture"]
    assert told["noCharge"]["solar"] is None  # what fills the battery is not known
    assert told["quiet"] == "run_quiet"


def test_the_sky_follows_the_sun(told: dict[str, Any]) -> None:
    assert told["light"] == ["day", "turn", "night", "day", "night", "day"]


def test_the_day_starts_at_local_midnight_also_when_the_clocks_change(
    told: dict[str, Any],
) -> None:
    assert told["midnights"] == [
        "2026-03-29T00:00:00.000Z", "2026-10-24T23:00:00.000Z",
        "2026-06-30T14:00:00.000Z", "2026-01-05T00:00:00.000Z",
    ]


def test_the_record_is_asked_for_once_and_kept_for_the_day(told: dict[str, Any]) -> None:
    power, level = told["asked"]

    assert (power["period"], power["units"]) == ("5minute", {"energy": "kWh"})
    assert power["statistic_ids"] == ["m", "x", "c", "d", "h"]
    assert level["entity_ids"] == ["sensor.soc"]
    assert told["kept"] == 180
    assert told["tomorrow"] is None
    assert told["gas"] == 2


def test_play_goes_through_the_day_and_can_be_taken_up_again(told: dict[str, Any]) -> None:
    assert told["play"] == {
        "wait": 70, "start": 0, "paused": 20, "resumed": 20, "turns": 160, "end": None,
    }


def test_each_page_has_an_icon(told: dict[str, Any]) -> None:
    assert told["icons"] == ["overview", "prices", "home", "bills", "plan"]
