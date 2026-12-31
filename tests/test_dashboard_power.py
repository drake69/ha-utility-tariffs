"""The picture on the bundled dashboard: the power of the home, live and as today is played back.

The script's own functions run under node with made-up meters. What is drawn is checked in a browser.
"""

from __future__ import annotations

import json
import re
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
    SOLAR_FILE,
    TILE_FILE,
    USES_FILE,
    YEAR_FILE,
)
from tests.support.fuel import setup_fuel

NODE = shutil.which("node")

HARNESS = """
globalThis.HTMLElement = class {};
const [, , tileFile, powerFile, boardFile] = process.argv;
const { story, store, Voice } = await import(tileFile);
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

// A charger with two cars, a tank and two heaters. The blue car charged from 1 to 5, the red one at noon.
const car = (id, name) => ({ id: `${id}.soc`, name, charging: `${id}.on`, plugged: `${id}.plug` });
const one = (id, part, shows, cars = []) => ({ id, part, look: { shows, cars } });
const drawn = [one("ev", "charger", { power: "p.ev" }, [car("blue", "Blue"), car("red", "Red")]), one("tank", "water", { power: "p.tank" }), one("hall", "heating", { power: "p.hall" }), one("loft", "heating", {})];
const said = (list) => list.map(([hour, s]) => ({ s: String(s), lu: (first + hour * HOUR) / 1000 }));
const level = {
  "sensor.soc": levels, "blue.soc": said([[-1, 30], [3, 55], [5, 80]]), "red.soc": said([[-1, 40]]), "blue.on": said([[-1, "off"], [1, "on"], [5, "off"]]), "red.on": said([[-1, "off"], [12, "on"]]),
  "blue.plug": said([[-1, "on"]]), "red.plug": said([[-1, "off"], [11, "on"]]),
};
const took = { ...used, ev: add(flat(1, 5, 7.2), flat(12, 13, 3.6)), tank: add(flat(4, 5, 3)), hall: add(flat(7, 9, 1)), loft: add(flat(7, 15, 0.5)) };
const powered = (p, more = {}) => ({ "p.ev": { state: String(p[0]), attributes: { unit_of_measurement: "kW" } }, "p.tank": { state: String(p[1]), attributes: { unit_of_measurement: "W" } }, "p.hall": { state: String(p[2]), attributes: { unit_of_measurement: "W" } }, "blue.soc": { state: "81" }, "red.soc": { state: "44" }, "blue.on": { state: "off" }, "red.on": { state: "off" }, "blue.plug": { state: "on" }, "red.plug": { state: "off" }, ...more });
record.asked = {}; record.held = {};
const requests = [], answer = async (message) => { requests.push(message); return message.type.startsWith("history") ? level : took; };
await record.refresh({ ...hass, callWS: answer }, tile);
await record.refresh({ ...hass, callWS: answer }, tile, drawn);
await record.refresh({ ...hass, callWS: answer }, tile, drawn);
const full = record.of(tile, new Voice(hass, tile));
const parts = (h, over = {}, list = drawn, phone = false, held = full) => {
  const here = { ...hass, states: { ...states, ...over } }, st = moment(story(tile, here, h === null ? null : first + h * HOUR), here, held, list), svg = powerPicture(st, phone);
  return { kw: Object.fromEntries(Object.entries(st.parts).map(([k, v]) => [k, r2(v.kw)])), cars: st.parts.charger?.cars.map((c) => [c.name, c.level, c.charging, c.away]), said: svg.match(/aria-label="([^"]*)"/)?.[1] ?? "", drawnCars: svg.split('class="car"').length - 1, levels: svg.split('class="level"').length - 1 };
};
const silent = [one("ev", "charger", {}, [{ id: "blue.soc", name: "Blue" }, { id: "red.soc", name: "Red" }])]; // only their levels
// A power that moves draws the picture again, and nothing else.
const { boards } = await import(boardFile);
const view = { innerHTML: "" }, painter = new TariffDashboard();
let draws = 0;
boards.held.e = { drawn };
Object.assign(painter, { config: { tariff: "e", page: "overview" }, page: "overview", at: null, shown: ["overview", 1152, 0], _hass: { ...hass, states: { ...states, ...powered([0, 0, 0]) } }, draw() { draws += 1; }, ask() {}, shadowRoot: { querySelector: (which) => (which === ".view" ? view : null) } });
store.tiles = [tile];
painter.hass = { ...hass, callWS: async () => ({}), states: { ...painter._hass.states, "p.tank": { state: "2500", attributes: { unit_of_measurement: "W" } } } };
out.repainted = [view.innerHTML.includes("Hot water 2.5 kW"), draws];
// The car's 7.2 kW is told at once, and the meters still show 2 kW in and 1 kW used, 3 going into the battery.
const lines = (h, over, list, more = {}, held = full) => {
  const here = { ...hass, states: { ...states, ...over } }, st = moment(story({ ...tile, ...more }, here, h), here, held, list);
  return { power: st.power && round(st.power), flow: st.flow.long, big: st.big, tile: st.tile.powers?.house, waiting: Boolean(st.waiting), picture: powerPicture(st, true) };
};
const fresh = { ...full, first: now - (full.stops.length * STEP), stops: full.stops.map((_, i) => now - (full.stops.length - i) * STEP) };
const unread = { "sensor.rate": { state: "unknown", attributes: {} } };
out.agree = {
  short: lines(null, powered([7.2, 0, 0]), drawn), within: lines(null, powered([0, 900, 800]), [{ ...drawn[1], within: true }, drawn[2]]),
  waiting: lines(null, { ...powered([7.2, 0, 0]), ...unread }, drawn, { powers: {} }, fresh), late: lines(null, unread, [], { powers: {} }, { ...fresh, stops: fresh.stops.map((at) => at - HOUR) }),
};
// The Energy dashboard's power sensors: a battery that gives counts up there.
const sensors = { grid: ["w.grid"], solar: ["w.sun"], battery: ["w.cell"] }, watt = (v) => ({ state: String(v), attributes: { unit_of_measurement: "W" } });
const sense = (grid, sun, cell, over = {}, more = {}) => {
  const here = { ...hass, states: { ...states, "w.grid": watt(grid), "w.sun": watt(sun), "w.cell": watt(cell), ...over } }, st = moment(story({ ...tile, ...more }, here, null), here, full, [], sensors);
  return { power: st.power && round(st.power), flow: st.flow.long, big: st.big, waiting: Boolean(st.waiting), powers: round(st.tile.powers), said: powerPicture(st, true).match(/aria-label="([^"]*)"/)[1] };
};
out.sensed = { giving: sense(720, 0, 1180), filling: sense(3040, 0, -1120), selling: sense(-1500, 2600, -600), started: sense(720, 0, 1180, unread, { powers: {} }), gone: sense("unavailable", 0, 1180) };
// The grid's meter still shows a load that has stopped. The battery gives 1.2 kW and the home's meter says 1.9.
const lag = (powers, more = {}) => lines(null, { "sensor.rate": { state: "0.6", attributes: { import_power_kw: powers.import, export_power_kw: powers.export } } }, [], { powers, ...more });
out.lagging = { gives: lag({ import: 3.04, export: 0, house: 1.9, battery_charge: 0, battery_discharge: 1.24 }), blind: lag({ import: 3, export: 0, house: 1.9, battery_discharge: 0 }, { meters: { ...tile.meters, battery_charge: undefined } }) };
const summed = (h, over, list, more = {}, using = null) => {
  const here = { ...hass, states: { ...states, ...over } };
  return powerPicture(moment(story({ ...tile, ...more }, here, h === null ? null : first + h * HOUR), here, full, list, using), true).match(/aria-label="([^"]*)"/)[1];
};
const basis = { entities: { ...tile.entities, unit_cost: "sensor.unit" } }, unit = { "sensor.unit": { state: "0.2", attributes: { always_on_w: 600 } } }, charger = [drawn[0]];
out.sums = {
  car: summed(null, powered([7.24, 0, 0]), charger), all: summed(null, powered([7.24, 2940, 380]), drawn),
  lagging: summed(null, { ...powered([6.7, 0, 0]), ...unit }, charger, { ...basis, powers: { import: 1, export: 0, house: 1, battery_charge: 0, battery_discharge: 0 }, entities: { ...basis.entities, cost_rate: undefined } }),
  sensors: summed(null, { ...powered([6.7, 0, 0]), ...unit, "w.grid": watt(8630), "w.sun": watt(0), "w.cell": watt(0) }, charger, basis, sensors),
  at4: summed(4.5, {}, drawn), at12: summed(12.5, {}, drawn), at8: summed(8, {}, drawn),
};
const single = [one("ev", "charger", { power: "p.ev" }, [{ id: "blue.soc", name: "A very long name for a car", charging: null, plugged: null }])];
out.devices = {
  asked: [requests.length, requests[2].statistic_ids.slice(-4), requests[3].entity_ids.length],
  live: parts(null, powered([7.2, 3000, 4])), rest: parts(null, powered([0, 0, 0])), unread: parts(null), at4: parts(4.5), at12: parts(12.5), at8: parts(8), hourly: parts(8, {}, drawn, false, null),
  long: parts(null, powered([7.2, 0, 0]), single, true), unknown: parts(null, powered([7.2, 0, 0]), [one("ev", "charger", { power: "p.ev" })]), none: parts(null, {}, []), filling: parts(3, {}, silent),
};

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
    for file in (*files, DEVICES_FILE, SOLAR_FILE, USES_FILE, YEAR_FILE):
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


def test_the_devices_that_run_are_in_the_live_picture(told: dict[str, Any]) -> None:
    live, rest = told["devices"]["live"], told["devices"]["rest"]

    # The loft heater has no power sensor, so its last five minutes stand for it.
    assert live["kw"] == {"charger": 7.2, "water": 3, "heating": 0.5}
    # Neither car says it is charging, and only the blue one is plugged in.
    assert live["cars"] == [["Blue", 81, True, False], ["Red", 44, False, True]]
    for text in ("Blue 7.2 kW", "Hot water 3.0 kW", "Heating 500 W"):
        assert text in live["said"]
    assert (live["drawnCars"], live["levels"]) == (2, 3)  # and the battery of the home
    # At rest the car and the tank are still drawn, with no label.
    assert rest["drawnCars"] == 2
    assert "Blue" not in rest["said"] and "Hot water" not in rest["said"]


def test_the_replay_shows_what_ran_and_which_car_was_charging(told: dict[str, Any]) -> None:
    night, noon, morning = (told["devices"][at] for at in ("at4", "at12", "at8"))

    assert night["kw"] == {"charger": 7.2, "water": 3, "heating": 0}
    assert night["cars"][0] == ["Blue", 55, True, False]
    assert "Blue 7.2 kW" in night["said"]
    assert noon["cars"][0] == ["Red", 40, True, False]
    assert "Red 3.6 kW" in noon["said"]
    assert "Blue 7.2 kW" in told["devices"]["filling"]["said"]  # only its battery rose
    assert morning["kw"] == {"charger": 0, "water": 0, "heating": 1.5}
    assert told["devices"]["hourly"]["kw"] == {}  # no record says what ran then


def test_the_home_never_uses_less_than_its_devices_draw(told: dict[str, Any]) -> None:
    short, within = told["agree"]["short"], told["agree"]["within"]

    # 7.2 for the car, 0.5 for a heater and 3 into the battery: the rest came from the grid.
    assert short["power"]["home"] == 7.7
    assert short["power"]["grid"] == pytest.approx(10.7 - short["power"]["solar"])
    assert short["flow"].startswith(f"Buying {short['power']['grid']:.1f} kW")
    assert short["tile"] == 7.7
    # A tank measured inside the heat pump is not added to it: 0.8 kW is less than the home's 1.
    assert within["power"]["home"] == 1


@pytest.mark.parametrize("case", ["car", "all", "lagging", "sensors", "at4", "at12", "at8"])
def test_the_labels_add_up(told: dict[str, Any], case: str) -> None:
    given = used = 0.0
    for name, amount, unit in re.findall(r"([A-Za-z ]+?)(?: \d+%)? ([\d.]+) (k?W)", told["sums"][case]):
        kw = float(amount) / (1 if unit == "kW" else 1000)
        if name.strip() in ("Grid", "Solar", "Discharging"):
            given += kw
        else:
            used += kw

    assert used > 0
    assert given == pytest.approx(used, abs=0.001)


def test_the_home_shows_what_the_labelled_devices_leave(told: dict[str, Any]) -> None:
    assert "Rest of home 1.9 kW" in told["sums"]["sensors"]
    assert "Blue 6.7 kW" in told["sums"]["sensors"]
    # The meters have not seen the car yet. What is always on still runs.
    assert "Rest of home 600 W" in told["sums"]["lagging"]


@pytest.mark.parametrize(
    ("case", "power", "said"),
    [
        ("giving", {"grid": 0.72, "battery": -1.2, "home": 1.9, "solar": 0},
         "Grid 720 W, Solar 0 W, Home 1.9 kW, Discharging 62% 1.2 kW"),
        ("filling", {"grid": 3, "battery": 1.1, "home": 1.9, "solar": 0},
         "Grid 3.0 kW, Solar 0 W, Home 1.9 kW, Charging 62% 1.1 kW"),
        ("selling", {"grid": -1.5, "battery": 0.6, "home": 0.5, "solar": 2.6},
         "To grid 1.5 kW, Solar 2.6 kW, Home 500 W, Charging 62% 600 W"),
    ],
)
def test_power_sensors_tell_the_power_of_the_same_moment(
    told: dict[str, Any], case: str, power: dict[str, float], said: str
) -> None:
    assert told["sensed"][case]["power"] == power
    assert told["sensed"][case]["said"] == said


def test_the_words_follow_the_power_sensors(told: dict[str, Any]) -> None:
    giving, selling = told["sensed"]["giving"], told["sensed"]["selling"]

    assert giving["flow"] == "Buying 0.7 kW at \u20ac0.300 per kWh"
    assert giving["big"] == "\u20ac0.22"
    assert giving["powers"]["battery_discharge"] == 1.2
    assert selling["flow"] == "Selling 1.5 kW at \u20ac0.100 per kWh"
    assert selling["big"] == "\u20ac0.15"


def test_power_sensors_need_no_time_after_a_restart(told: dict[str, Any]) -> None:
    assert told["sensed"]["started"]["waiting"] is False
    assert told["sensed"]["started"]["power"]["home"] == 1.9


def test_the_meters_are_read_when_a_power_sensor_says_nothing(told: dict[str, Any]) -> None:
    assert told["sensed"]["gone"]["power"] == {"grid": 2, "battery": 3, "home": 1, "solar": 2}


def test_the_figures_add_up_when_one_meter_lags(told: dict[str, Any]) -> None:
    gives, blind = told["lagging"]["gives"]["power"], told["lagging"]["blind"]["power"]

    assert gives == {"grid": 3, "battery": -1.2, "home": 4.2, "solar": 0}
    # What fills this battery has no meter, so the sum says nothing of the home.
    assert blind["home"] == 1.9


def test_the_labels_stay_while_the_meters_start(told: dict[str, Any]) -> None:
    waiting, late = told["agree"]["waiting"], told["agree"]["late"]

    assert waiting["waiting"] is True
    assert waiting["power"]["home"] == 7.7
    for label in ("Grid", "Rest of home", "Solar", "Battery"):
        assert label in waiting["picture"]
    assert late["power"] is None  # an hour old says nothing of now


def test_a_power_that_moves_redraws_the_picture_alone(told: dict[str, Any]) -> None:
    assert told["repainted"] == [True, 0]


def test_a_car_is_named_only_when_it_is_known(told: dict[str, Any]) -> None:
    long, unknown = told["devices"]["long"], told["devices"]["unknown"]

    assert "A very long…" in long["said"]
    assert "Car charger 7.2 kW" in unknown["said"]
    assert unknown["drawnCars"] == 1
    assert told["devices"]["none"]["drawnCars"] == 0


def test_the_record_is_read_again_when_the_devices_are_known(told: dict[str, Any]) -> None:
    assert told["devices"]["asked"] == [4, ["ev", "tank", "hall", "loft"], 7]


def test_play_goes_through_the_day_and_can_be_taken_up_again(told: dict[str, Any]) -> None:
    assert told["play"] == {
        "wait": 70, "start": 0, "paused": 20, "resumed": 20, "turns": 160, "end": None,
    }


def test_each_page_has_an_icon(told: dict[str, Any]) -> None:
    assert told["icons"] == ["overview", "prices", "home", "bills", "plan"]
