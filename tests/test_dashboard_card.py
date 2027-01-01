"""The card the bundled dashboard is drawn with: its pages, its files and its words."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.core import HomeAssistant
from homeassistant.setup import async_setup_component

from custom_components.utility_tariffs.const import CONF_IMPORT_ENERGY
from custom_components.utility_tariffs.dashboard import CARD, CARD_PAGES, build_dashboard
from custom_components.utility_tariffs.dashboard_text import TEXT_DIR
from custom_components.utility_tariffs.strategy import (
    BOARD_FILE,
    BOARD_PATH,
    DEVICES_FILE,
    POWER_FILE,
    SOLAR_FILE,
    TILE_FILE,
    USES_FILE,
    WORD_LANGUAGES,
    WORDS_FOLDER,
    WORDS_PATH,
    YEAR_FILE,
)
from tests.support.fuel import DATA, GAS, NOON, WATER, coordinator_of, setup_fuel
from tests.support.meters import METER, set_meter
from tests.support.utility import add_first

GAP = re.compile(r"\{(\w+)\}")
NODE = shutil.which("node")


async def test_every_page_someone_saved_still_opens_and_shows_the_same_subject(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, use_store: Callable[..., Path]
) -> None:
    freezer.move_to(NOON)
    set_meter(hass, METER, 100.0)
    await setup_fuel(hass, GAS)
    entry = await setup_fuel(hass, DATA, options={CONF_IMPORT_ENERGY: METER})

    classic = await build_dashboard(hass)
    cards = await build_dashboard(hass, look="cards")

    assert classic is not None and cards is not None
    kept = ("path", "title", "icon", "subview", "back_path")
    assert [[v.get(k) for k in kept] for v in cards["views"]] == [
        [v.get(k) for k in kept] for v in classic["views"]
    ]
    for view in cards["views"]:
        [card] = view["cards"]
        service = "gas" if view["path"].startswith("gas") else "electricity"
        assert card == {
            "type": CARD,
            "tariff": coordinator_of(entry, service).fuel.key,
            "page": CARD_PAGES.get(view["path"], "overview"),
        }
    opened = {v["path"]: v["cards"][0]["page"] for v in cards["views"]}
    assert opened["bill"] == "overview"
    assert set(CARD_PAGES) <= set(opened)  # each address named still exists


async def test_a_page_with_an_older_script_gets_the_classic_look(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, use_store: Callable[..., Path]
) -> None:
    freezer.move_to(NOON)
    await setup_fuel(hass)

    assert await build_dashboard(hass, look="classic") == await build_dashboard(hass)
    assert CARD not in json.dumps(await build_dashboard(hass))


async def test_a_water_tariff_keeps_its_own_tab(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, stores: list[str]
) -> None:
    freezer.move_to(NOON)
    await setup_fuel(hass, WATER)

    classic = await build_dashboard(hass)
    cards = await build_dashboard(hass, look="cards")

    assert classic is not None and cards is not None
    assert [(v["title"], v["path"], v["icon"]) for v in cards["views"]] == [
        (v["title"], v["path"], v["icon"]) for v in classic["views"]
    ]


async def test_a_utility_of_your_own_keeps_its_name_and_path(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, use_store: Callable[..., Path]
) -> None:
    freezer.move_to(NOON)
    await add_first(
        hass, "LPG tank", "l", {"typical_amount": 60.0, "typical_per": "month"}
    )

    classic = await build_dashboard(hass)
    cards = await build_dashboard(hass, look="cards")

    assert classic is not None and cards is not None
    assert [(v["title"], v["path"]) for v in cards["views"]] == [
        (v["title"], v["path"]) for v in classic["views"]
    ]


async def test_the_card_and_its_words_are_served(
    hass: HomeAssistant, hass_client: Callable[..., Any], use_store: Callable[..., Path]
) -> None:
    assert await async_setup_component(hass, "http", {})
    await setup_fuel(hass)
    client = await hass_client()

    script = await client.get(BOARD_PATH)
    words = await client.get(f"{WORDS_PATH}/de.json")
    unknown = await client.get(f"{WORDS_PATH}/xx.json")

    assert await script.text() == BOARD_FILE.read_text(encoding="utf-8")
    assert (await words.json(content_type=None))["today"] == "heute"
    assert unknown.status == 404


# The card's own functions, run under node with a made-up tariff and board.
HARNESS = """
globalThis.HTMLElement = class {};
const [, , tileFile, boardFile, words] = process.argv;
const { WORDS, story, store, nearest, scale } = await import(tileFile);
const { DRAW, View, bannerWords, boards, devices, freshDates, freshDevices, DashboardEditor, sizeOf, TariffDashboard } = await import(boardFile);
const { freshPay } = await import("./utility-tariffs-year.js");
const fs = await import("node:fs");
const english = { ...WORDS.en };
for (const file of fs.readdirSync(words)) WORDS[file.split(".")[0]] = JSON.parse(fs.readFileSync(`${words}/${file}`, "utf8"));
const HOUR = 3600000, now = Date.now(), midnight = now - (now % (24 * HOUR));
const iso = (ms) => new Date(ms).toISOString();
const band = (from, to, name, price, level) => ({
  start: iso(midnight + from * HOUR), end: iso(midnight + to * HOUR), price, export_price: 0.1, band: name, level,
});
const names = ["cost_rate", "bill_so_far", "last_bill", "import_price", "savings_this_period", "solar_savings_this_period",
  "battery_savings_this_period", "savings_share_this_period", "unit_cost", "possible_saving", "tariff_history"];
const tile = {
  key: "e", service: "electricity", title: "A plan", path: "bill", currency: "EUR", price_unit: "EUR/kWh",
  entities: Object.fromEntries(names.map((name) => [name, `sensor.${name}`])),
  battery_soc: null, meters: { import: "m", export: "x", house: "h", battery_discharge: "b" }, statistics: { import: "i", export: "x" },
  dynamic: false, out_of_date: null, prices: [band(0, 24, "Day", 0.3, "high"), band(24, 48, "Night", 0.15, "low")],
  powers: { import: 2 }, cost_today: 1.5, saved_today: 0.5, best_times: [], cheaper: null,
};
const state = (value, attributes = {}) => ({ state: String(value), attributes });
const states = {
  "sensor.cost_rate": state(0.6, { import_power_kw: 2, export_power_kw: 0 }), "sensor.last_bill": state(100), "sensor.import_price": state(0.3),
  "sensor.bill_so_far": state(40, { projected_bill: 90.4, days_priced: 12, days_in_period: 30, rows: [
    { line: "Day", paid: 30, projected: 75, last: 80 }, { line: "Levy", paid: 0, projected: 0, last: 0 }, { line: "Total", paid: 40, projected: 90.4, last: 100, total: true }] }),
  "sensor.savings_this_period": state(25, { daily: [["2026-11-01", 3], ["2026-11-02", 5.03], ["2026-11-03", 0.8]].map(([date, saved]) => ({ date, saved })) }), "sensor.savings_share_this_period": state(38), "sensor.unit_cost": state(0.21, { daily_kwh: 12, always_on_w: 300, always_on_cost: 46, days: 28 }),
  "sensor.possible_saving": state(20, { days: 28, ways: [{ kind: "battery_empty", amount: 8, stops_at: 1155, days: 18, of_days: 28, short_kwh: 4.1, filled_days: 3 }, { kind: "always_on", amount: 12, watts: 322, per_watts: 50 }] }),
  "sensor.tariff_history": state("2026-10-12"),
};
const bill = (start, end, total, sold, without) => ({
  start, end, confirmed: false, billed: null, difference: null, difference_percent: null, days: 30, whole: true, coverage: 1, total, sold, without, kwh: 200, plan: "A plan", price_changed: false,
  why: end > "2026-10" ? { use: -20, price: 5, days: 3, sold: -80, fixed: 1, peak: 2 } : {},
  lines: [{ line: "tier_1", paid: total + sold - 20, kind: "tiered_energy", kwh: 200, days: null }, { line: "Standing", paid: 20, kind: "per_day", kwh: null, days: 30 }, { line: "Export", paid: -sold, kind: "export_credit", kwh: 50, days: null }],
});
const range = (bills, cheapest) => ({
  bills, rank: 2, compared: 9, cheapest, saving: 30 * bills, worth_suggesting: true, first: "2026-08-01", last: "2026-10-31", summary: null,
  plans: [{ rank: 1, name: cheapest, bill: 70 * bills, yours: false }, { rank: 2, name: "Your plan", bill: 100 * bills, yours: true }],
  lines: { "Your plan": [{ line: "Day", paid: 100 * bills }], [cheapest]: [{ line: "Day", paid: 70 * bills }] },
});
const days = [{ date: "2026-11-01", total: 3, sold: 1 }, { date: "2026-11-02", total: 4, sold: 0 }];
boards.held.e = {
  key: "e", bills: [bill("2026-09-01", "2026-09-30", 110, 10, 170), bill("2026-10-01", "2026-10-31", -5, 90, 130)],
  this_bill: { days, sold: 1, sold_heading: 12, without_heading: 140 },
  comparison: { over: 3, longest: 3, months: 1, year: 12, select: "select.over", ranges: [range(1, "Winter plan"), range(3, "Summer plan")] },
  dates: { start: "2026-11-01", end: "2026-11-30", confirmed: false, today: "2026-11-12", ask: null },
  unset: [{ meter: "battery_charge", candidates: [] }],
};
const plain = (html) => html.replace(/<(style|svg)[\\s\\S]*?<\\/\\1>/g, " ").replace(/<[^>]+>/g, " ").replace(/\\s+/g, " ");
const drawn = (language, page, { over = {}, card = {}, one = tile, user = {} } = {}) => {
  const hass = { locale: { language, time_format: "24" }, config: { time_zone: "UTC" }, states: { ...states, ...over }, callWS: async () => ({ days }) };
  Object.assign(hass, { user: { is_admin: true } }, user);
  const view = new View({ _hass: hass, config: {}, bill: null, dev: freshDevices(), ...card }, one, story(one, hass));
  const b = bannerWords(view, page === "one" ? "overview" : page);
  return { body: plain(DRAW[page](view)), raw: DRAW[page](view), banner: [b.lead, b.big, b.unit, plain(b.flow), b.until].join(" | ") };
};
// Made-up devices. The figures add up: 6 + 3 + 1 for the devices, 10 for the rest, 40 for the bill.
const looks = (kind, icon) => ({ kind, icon, shows: {}, cars: [], awake: ["06:00", "23:00"] });
const used = (id, name, cost, kwh, sources) => ({ id, look: id && looks("cook", "mdi:stove"), name, cost, kwh, without: cost + 1, sources, hours: Array.from({ length: 24 }, (_, h) => (h === 7 ? kwh / 12 : 0)) });
const part = (from, kwh, cost) => ({ from, kwh, cost });
const oven = used("sensor.oven", "Oven <b>", 6, 30, [part("solar", 5, 0), part("battery", 5, 1), part("grid_cheap", 10, 1.5), part("grid_dear", 10, 3.5)]);
const costsOf = (range, more = {}) => ({
  range, first: "2026-11-01", last: "2026-11-12", slots: 30, days: 12, house: true, one_rate: false, cost: 20, kwh: 100, without: 32, bills: ["2026-10-31"],
  devices: [used("sensor.fridge", "Fridge", 1, 5, [part("grid_dear", 5, 1)]), oven, used("sensor.car", "Car", 3, 15, [part("grid_cheap", 15, 3)]), used("sensor.idle", "Idle", 0, 0, [])],
  rest: used(undefined, undefined, 10, 50, [part("grid_dear", 50, 10)]),
  bars: [{ name: "2026-11-01", at: 0, cost: 15, devices: { "sensor.oven": 6, "sensor.car": 3 } }, { name: "2026-11-03", at: 2, cost: 5, devices: { "sensor.fridge": 1 } }],
  bill: { total: 40, sold: 4, stored: 1.5, battery_sold: 0.5, other: 22 }, ...more,
});
const say = (range, costs, end = "", listed = 4) => { const id = `e ${range} ${end}`; devices.asked[id] = Date.now(); devices.held[id] = { listed, costs }; };
const hourBars = [{ name: "7", at: 7, cost: 20, devices: { "sensor.oven": 6 } }], billBars = [{ name: "2026-09-30", at: 0, cost: 12, devices: {} }, { name: "2026-10-31", at: 1, cost: 8, devices: { "sensor.car": 3 } }];
say("bill", costsOf("bill"));
say("bill", costsOf("bill", { one_rate: true, bill: null }), "2026-10-31");
say("today", costsOf("today", { slots: 24, days: 1, bars: hourBars }));
say("year", costsOf("year", { slots: 2, bars: billBars }));
const lamp = used("sensor.lamp", "Lamp", 0, 4, [part("solar", 4, 0)]);
say("week", costsOf("week", { house: false, solar: false, bill: null, devices: [...costsOf("week").devices, lamp] }));
const unseen = used("sensor.oven", "Oven", 1, 10, [part("battery", 5, 0), part("grid_dear", 5, 1)]);
say("bill", costsOf("bill", { devices: [{ ...unseen, unpriced: 5 }], unpriced: 12.5 }), "2026-08-31");
say("bill", costsOf("bill", { devices: [{ ...unseen, unpriced: 0.04 }], unpriced: 0.2 }), "2026-07-31");
const spare = { kind: "spare_load", amount: 7.5, load_kw: 5.75, highest_kw: 3.2, days: 365, per_kw: 1, averaged: false };
const spared = (language, more) => drawn(language, "plan", { over: { "sensor.possible_saving": state(7.5, { days: 28, ways: [{ ...spare, ...more }] }) } });
const spares = Object.fromEntries(Object.keys(WORDS).map((language) => [language, { sensor: spared(language, {}), meter: spared(language, { averaged: true }) }]));
const ranAt = (kwh, cost) => ({ start: "2026-11-11T19:05:00+00:00", end: "2026-11-11T20:15:00+00:00", kwh, cost });
for (const id of ["sensor.oven", "sensor.car"]) devices.told[`e device_more ${id}`] = { asked: Date.now(), found: { runs: id === "sensor.oven" ? [ranAt(1.2, 0.31)] : [], warm: null, tips: [] } };
devices.told["e device_ways"] = { asked: Date.now(), found: [{ id: "sensor.oven", name: "Oven <b>", kind: "left_on", saving: 1.5, count: 2, of: 10 }] };
const dev = (language, change, more = {}) => drawn(language, "home", { card: { dev: { ...freshDevices(), ...change } }, ...more });
const row = (id, short, name, more = {}) => ({ id: `sensor.${id}`, short, name, listed: false, on: false, inside: null, ...more });
const inCosts = { listed: true, on: true };
const listOf = (costs) => ({ groups: [
  { id: "oven", name: "Oven plug", area: "Kitchen", where: "in", sensors: [row("oven", "Energy", "Oven <b>", inCosts), row("oven_today", "Energy today", "Oven plug Energy today")] },
  { id: "pump", name: "Heat pump", area: "", where: "in", sensors: [row("heating", "Heating", "Heating", inCosts), row("water", "Water", "Hot water", { ...inCosts, inside: "sensor.oven" })] },
  { id: "sensor.grill", name: "Grill", area: "", where: "out", sensors: [row("grill", "Grill", "Grill", { listed: true })] },
  { id: "sensor.lamp", name: "Lamp", area: "Hall", where: "new", sensors: [row("lamp", "Lamp", "Lamp")] },
], costs });
const showing = (language) => {
  devices.lists.e = listOf({ ours: false, replaces: ["My price"] });
  const found = {
    open: dev(language, { open: "sensor.oven" }), rest: dev(language, { open: "rest", range: "year" }), today: dev(language, { range: "today", open: "sensor.car" }),
    old: dev(language, { end: "2026-10-31", open: "sensor.oven" }), bare: dev(language, { range: "week", open: "sensor.lamp" }), unread: dev(language, { end: "2026-09-30" }), unseen: dev(language, { end: "2026-08-31", open: "sensor.oven" }), rounding: dev(language, { end: "2026-07-31", open: "sensor.oven" }),
    list: dev(language, { choosing: true }), opened: dev(language, { choosing: true, open: "oven" }), several: dev(language, { choosing: true, open: "pump", out: true }),
    emptied: dev(language, { choosing: true, open: "sensor.grill", failed: true }), replacing: dev(language, { choosing: true, asking: { what: "costs" } }),
  };
  devices.lists.e = listOf({ ours: false, replaces: ["0.3"] });
  found.fixed = dev(language, { choosing: true, asking: { what: "costs" } });
  devices.lists.e = { groups: [], costs: { ours: true, replaces: [] } };
  found.settled = dev(language, { choosing: true });
  devices.lists.e = null;
  found.waiting = dev(language, { choosing: true });
  const kept = devices.held["e bill "];
  devices.held["e bill "] = { listed: 0, costs: null };
  found.none = dev(language, {});
  found.visitor = dev(language, {}, { user: { user: { is_admin: false } } });
  devices.held["e bill "] = { listed: 2, costs: null };
  found.empty = dev(language, {});
  devices.held["e bill "] = kept;
  return found;
};
const r2 = (v) => Math.round(v * 1000) / 1000;
const pages = {};
for (const language of Object.keys(WORDS)) for (const page of Object.keys(DRAW)) (pages[language] ??= {})[page] = drawn(language, page);
const offer = (start, end, more) => ({ name: "Happy <b>", start, end, percent_off: 100, price: null, covers: "all", ...more });
const later = (hours) => new Date(Date.now() + hours * 3600000).toISOString();
const offers = [offer(later(-1), later(1), {}), offer(later(24), later(25), { percent_off: 50 }), offer(later(72), later(74), { covers: "energy" }), offer(later(96), later(97), { percent_off: null, price: 0.45 })];
const offered = Object.fromEntries(Object.keys(WORDS).map((language) => [language, drawn(language, "prices", { one: { ...tile, offers } })]));
const stepped = drawn("en", "one", { one: { ...tile, service: "gas" }, over: { "sensor.bill_so_far": state(40, { projected_bill: 900, tier: 2, tier_count: 2, tier_price: 0.5, tier_kwh_left: null, rows: [{ line: "tier_1", paid: 30, projected: 700, last: null }, { line: "Total", paid: 40, projected: 900, last: 100, total: true }] }) } });
globalThis.CustomEvent = class { constructor(type, init) { Object.assign(this, { type }, init); } };
const picked = (config, look) => {
  const editor = new DashboardEditor(), sent = [];
  const root = { innerHTML: "", querySelectorAll: () => [] };
  Object.assign(editor, { shadowRoot: root, dispatchEvent: (event) => sent.push(event) });
  editor.setConfig(config);
  editor.hass = { locale: { language: "en" } };
  const shown = /value="(\\w+)" checked/.exec(root.innerHTML)[1];
  editor.choose(look);
  return { shown, type: sent[0].type, config: sent[0].detail.config };
};
const type = "custom:utility-tariffs";
const chosenLooks = { classic: picked({ type }, "classic"), back: picked({ type, look: "classic" }, "new") };
const shownDevices = Object.fromEntries(Object.keys(WORDS).map((language) => [language, showing(language)]));
const sent = [], element = new TariffDashboard();
store.tiles = [tile];
Object.assign(element, { config: { tariff: "e", page: "home" }, page: "home", draw() {}, shadowRoot: { querySelector: () => ({ focus() {}, getBoundingClientRect: () => ({ top: 0 }) }) } });
element._hass = { callWS: async ({ type, key, ...rest }) => { if (type === "utility_tariffs/board") return boards.held.e; sent.push({ type, ...rest }); if (rest.name === "refused") throw new Error("no"); return listOf({ ours: false, replaces: ["My price"] }); } };
console.error = () => {};
const settle = () => new Promise((done) => setTimeout(done));
const opened = [];
for (const [what, v] of [["devchoose", ""], ["devtake", "oven"], ["devleave", "oven"], ["devtake", "sensor.lamp"], ["devtick", "sensor.oven_today"], ["devtick", "sensor.oven"], ["devtick", "sensor.grill"], ["devcosts", ""], ["devcosts", "replace"]]) {
  element.devClicked(what, v);
  await settle();
  opened.push(element.dev.open);
}
const typed = (dataset, value) => element.changed({ target: { dataset, value } });
await typed({ name: "sensor.oven" }, " Big oven ");
await typed({ group: "pump" }, "sensor.oven");
await typed({ group: "oven" }, "");
const drew = [];
element.draw = () => drew.push(1);
element.shadowRoot.activeElement = { matches: () => true };
element.redraw();
element.shadowRoot.activeElement = null;
element.redraw();
element.draw = () => {};
const left = Object.keys(devices.held);
await element.changeDevice({ change: "name", device: "sensor.oven", name: "refused" });
const changes = { sent, left, failed: element.dev.failed, opened, drew: drew.length };
const box = (left, right, top, bottom) => ({ left, right, top, bottom, width: right - left });
const boxes = [["up", box(0, 10, 50, 100)], ["down", box(0, 10, 100, 120)], ["short", box(12, 22, 99, 100)]];
const hits = { above: nearest(boxes, 5, 10), below: nearest(boxes, 5, 130), short: nearest(boxes, 17, 10), gap: nearest(boxes, 11.8, 60), far: nearest(boxes, 90, 60) };
const lines = [0.05, 5.03, 1758].map((top) => scale(top, (v) => v, (v) => `<${r2(v)}>`).match(/&lt;[^&]+/g).map((word) => Number(word.slice(4))));
const dated = (language, change, { ask = null, billed = {}, ...more } = {}) => {
  const board = boards.held.e;
  boards.held.e = { ...board, dates: { ...board.dates, ask }, bills: [board.bills[0], { ...board.bills[1], ...billed }] };
  const found = drawn(language, "bills", { card: { bill: "2026-10-31", dates: { ...freshDates(), ...change } }, ...more });
  boards.held.e = board;
  return found;
};
const october = { end: "2026-10-31", day: "2026-11-02", amount: "105" };
const seen = { start: "2026-10-01", end: "2026-11-02", days: 33, total: 98.5, coverage: 1, whole: true, waiting: 0, billed: 105, difference: 6.5, difference_percent: 6.6 };
const datesShown = Object.fromEntries(Object.keys(WORDS).map((language) => [language, {
  list: dated(language, {}, { ask: "2026-10-31" }), open: dated(language, { ...october, preview: seen }), part: dated(language, { ...october, preview: { ...seen, whole: false, coverage: 0.4, total: null, difference: null } }),
  refused: dated(language, { ...october, failed: "bill_end_outside" }), saved: dated(language, october, { billed: { confirmed: true, billed: 90, difference: -4, difference_percent: -4.3 } }),
  visitor: dated(language, {}, { ask: "2026-10-31", user: { user: { is_admin: false } } }),
}]));
const unranked = (comparing) => {
  const board = boards.held.e;
  boards.held.e = { ...board, comparison: null, comparing };
  const page = drawn("en", "plan").body;
  boards.held.e = board;
  return page;
};
const waits = { none: unranked(false), soon: unranked(true) };
const clock = Date.now, asks = [];
for (const [key, board] of [["soon", { comparison: null, comparing: true }], ["held", { comparison: {}, comparing: true }]]) {
  Object.assign(boards, { held: { ...boards.held, [key]: board }, asked: { ...boards.asked, [key]: clock() } });
  Date.now = () => clock() + 25000;
  await boards.refresh({ callWS: async () => { asks.push(key); return board; } }, key);
  Date.now = clock;
}
waits.asks = asks;
const wrote = [], dating = new TariffDashboard();
Object.assign(dating, { config: { tariff: "e", page: "bills" }, page: "bills", bill: "2026-10-31", draw() {}, shadowRoot: { querySelector: () => null } });
dating._hass = { locale: { language: "en" }, config: { time_zone: "UTC" }, states, callWS: async (message) => { wrote.push(message); if (message.last_day === "2026-12-24") throw Object.assign(new Error("no"), { code: "bill_end_future" }); return message.type.endsWith("board") ? boards.held.e : seen; } };
dating.dateClicked("dateopen", "2026-10-31");
await dating.changed({ target: { dataset: { bill: "day" }, value: "2026-12-24" } });
const refusedAs = dating.dates.failed;
await dating.changed({ target: { dataset: { bill: "day" }, value: "2026-11-02" } });
await dating.changed({ target: { dataset: { bill: "amount" }, value: "105" } });
dating.dateClicked("datesave", "");
await settle(); await settle();
const datesRun = { shown: datesShown, wrote: wrote.filter((one) => one.type.includes("bill_end")), refusedAs, bill: dating.bill, open: dating.dates.end };
const forecast = { low: 1184.2, likely: 1480.4, high: 1776.5, from: "2026-11-12", to: "2027-11-11", method: "last_year", change_percent: 4, repeats_prices: false };
const payment = { amount: 90, pay_day: 5, settles: "2027-05-31", opened: "2026-11-01", opening: -20.5 };
const account = { paid: 90, spent: 60, balance: 9.5, at_settlement: { low: -400, likely: -210.4, high: 40 }, suggested: 121.2, settling: false, verdict: "short", recorded: 1 };
const yearly = (language, found, { pay = {}, ...more } = {}) => {
  devices.told["e year"] = { asked: Date.now(), found: { today: "2026-11-12", reason: null, forecast, payment: null, account: null, ...found } };
  return drawn(language, "bills", { card: { pay: { ...freshPay(), ...pay } }, ...more });
};
const visitor = { user: { user: { is_admin: false } } };
const yearShown = Object.fromEntries(Object.keys(WORDS).map((language) => [language, {
  plain: yearly(language, {}), visitor: yearly(language, {}, visitor), part: yearly(language, { forecast: { ...forecast, method: "part_of_last_year" } }),
  feed: yearly(language, { forecast: { ...forecast, method: "recent_days", repeats_prices: true } }), days: yearly(language, { forecast: null, reason: "days" }), prices: yearly(language, { forecast: null, reason: "prices" }),
  load: yearly(language, { forecast: null, reason: "load" }), short: yearly(language, { payment, account }), gaps: yearly(language, { payment, account: { ...account, verdict: "over", recorded: 0.6 } }),
  right: yearly(language, { payment, account: { ...account, verdict: "on_track" } }, visitor), settling: yearly(language, { payment, account: { ...account, settling: true } }),
  form: yearly(language, { payment, account }, { pay: { open: true, amount: '9"><b>', failed: "payment_settles" } }), fresh: yearly(language, {}, { pay: { open: true, failed: "missing" } }), broken: yearly(language, {}, { pay: { open: true, failed: "x", busy: true } }),
}]));
yearly("en", { payment, account });
const paid = [], paying = new TariffDashboard();
store.tiles = [tile];
Object.assign(paying, { config: { tariff: "e", page: "bills" }, page: "bills", draw() {}, shadowRoot: { querySelector: () => null } });
paying._hass = { ...dating._hass, callWS: async (message) => { if (message.type.includes("payment")) paid.push(message); if (message.settles === "2030-01-01") throw Object.assign(new Error("no"), { code: "payment_settles" }); if (message.type.endsWith("tiles")) return { tiles: [tile] }; return message.type.endsWith("board") ? boards.held.e : { today: "2026-11-12", forecast, payment, account }; } };
paying.payClicked("payopen");
const opensWith = { ...paying.pay };
let redrawn = 0;
paying.draw = () => { redrawn += 1; };
paying.redraw();
const heldWhileOpen = redrawn === 0;
const typePay = (name, value) => paying.changed({ target: { dataset: { pay: name }, value } });
const faults = [];
await typePay("amount", "");
paying.payClicked("paysave"); await settle(); faults.push(paying.pay.failed);
await typePay("amount", "120"); await typePay("settles", "2030-01-01");
paying.payClicked("paysave"); await settle(); faults.push(paying.pay.failed);
await typePay("settles", "2027-06-30"); await typePay("balance", "-12.5");
paying.payClicked("paysave"); await settle(); faults.push(paying.pay.failed);
const closed = !paying.pay.open;
paying.payClicked("payopen"); paying.payClicked("payopen");
const closedAgain = !paying.pay.open;
paying.payClicked("paystop"); await settle();
const yearRun = { shown: yearShown, paid, opensWith, heldWhileOpen, faults, closed: closed && closedAgain };
const budget = { amount: 80, spent: 40, heading: 90.4, left: -10.4, verdict: "heading_over" };
const budgets = Object.fromEntries(Object.keys(WORDS).map((language) => {
  const none = { unset: drawn(language, "bills").body, seen: drawn(language, "bills", visitor).body };
  boards.held.e.budget = budget;
  const set = { bills: drawn(language, "bills").body, overview: drawn(language, "overview").body,
    form: drawn(language, "bills", { card: { budget: { open: true, amount: '9"><b>', busy: false, failed: true } } }).raw };
  delete boards.held.e.budget;
  return [language, { ...none, ...set }];
}));
const needsOf = (user) => {
  const one = { ...tile, powers: null }, hass = { locale: { language: "en", time_format: "24" }, config: { time_zone: "UTC" }, states, user };
  return plain(TariffDashboard.prototype.needs(new View({ _hass: hass, config: {}, bill: null, dev: freshDevices() }, one, story(one, hass))));
};
const settings = Object.fromEntries([["admin", {}], ["visitor", visitor]].map(([who, user]) => [who, {
  plan: drawn("en", "plan", user).raw, home: drawn("en", "home", user).body, needs: needsOf({ is_admin: who === "admin" }),
}]));
const sizes = [390, 699, 700, 799, 800, 890, 943, 944, 1240].map((width) => sizeOf(width));
console.log(JSON.stringify({ settings, sizes, budgets, year: yearRun, waits, dates: datesRun, english, pages, stepped, offered, looks: chosenLooks, hits, lines, devices: shownDevices, changes, spares }));
"""


@pytest.fixture(scope="module")
def card_run(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Any]:
    """The page the card draws, under node. The scripts are copied as modules node can import."""
    if NODE is None:
        pytest.skip("node is not installed")
    folder = tmp_path_factory.mktemp("card")
    (folder / "package.json").write_text('{"type": "module"}', encoding="utf-8")
    for file in (TILE_FILE, POWER_FILE, DEVICES_FILE, SOLAR_FILE, USES_FILE, YEAR_FILE, BOARD_FILE):
        shutil.copy(file, folder / file.name)
    harness = folder / "run.js"
    harness.write_text(HARNESS, encoding="utf-8")
    done = subprocess.run(
        [NODE, str(harness), f"./{TILE_FILE.name}", f"./{BOARD_FILE.name}", str(WORDS_FOLDER)],
        capture_output=True, text=True, check=False, cwd=folder,
    )
    assert done.returncode == 0, done.stderr
    run: dict[str, Any] = json.loads(done.stdout.strip().splitlines()[-1])
    return run


def test_the_words_come_in_every_language_the_dashboard_has() -> None:
    files = {path.stem for path in WORDS_FOLDER.glob("*.json")}

    assert files == set(WORD_LANGUAGES) == {path.stem for path in TEXT_DIR.glob("*.json")}


@pytest.mark.parametrize("language", WORD_LANGUAGES)
def test_every_word_is_translated_and_keeps_its_values(
    card_run: dict[str, Any], language: str
) -> None:
    english = card_run["english"]
    words = json.loads((WORDS_FOLDER / f"{language}.json").read_text("utf-8"))

    assert set(words) == set(english)
    for key, text in english.items():
        assert words[key].strip(), key
        assert sorted(GAP.findall(words[key])) == sorted(GAP.findall(text)), key


def test_the_editor_sets_the_look_and_takes_it_out_again(card_run: dict[str, Any]) -> None:
    kind = "custom:utility-tariffs"
    assert card_run["looks"] == {
        "classic": {
            "shown": "new", "type": "config-changed", "config": {"type": kind, "look": "classic"},
        },
        "back": {"shown": "classic", "type": "config-changed", "config": {"type": kind}},
    }


def test_every_page_is_drawn_whole_in_every_language(card_run: dict[str, Any]) -> None:
    for language, pages in card_run["pages"].items():
        for page, drawn in pages.items():
            text = f"{drawn['banner']} {drawn['body']}"
            assert drawn["body"].strip(), (language, page)
            for fault in ("undefined", "NaN", "null", "[object"):
                assert fault not in text, (language, page, fault)
            assert not GAP.search(text), (language, page)


def test_the_devices_are_drawn_whole_in_every_language(card_run: dict[str, Any]) -> None:
    for language, states in card_run["devices"].items():
        for name, drawn in states.items():
            for fault in (r"undefined", r"NaN", r"\bnull\b", r"\[object", r"Oven <b>"):
                assert not re.search(fault, drawn["raw"]), (language, name, fault)
            assert not GAP.search(drawn["body"]), (language, name)


def test_the_bill_dates_are_drawn_whole_in_every_language(card_run: dict[str, Any]) -> None:
    for language, states in card_run["dates"]["shown"].items():
        for name, drawn in states.items():
            for fault in (r"undefined", r"NaN", r"\bnull\b", r"\[object"):
                assert not re.search(fault, drawn["raw"]), (language, name, fault)
            assert not GAP.search(drawn["body"]), (language, name)


def test_the_last_day_of_a_bill_is_given_and_checked(card_run: dict[str, Any]) -> None:
    states = card_run["dates"]["shown"]["en"]

    assert "Has your bill come? It was due to end on Oct 31" in states["list"]["body"]
    assert "Nov 1 – 30, 2026 Running now, estimated" in states["list"]["body"]
    assert "Go back to the estimate" not in states["open"]["body"]  # nothing is saved yet
    assert "33 days. Your meter makes it €98.50. Your bill is €6.50 more" in states["open"]["body"]
    assert "Your meter recorded only 40% of it" in states["part"]["body"]
    assert "That day belongs to another bill." in states["refused"]["body"]
    saved = states["saved"]["body"]
    assert "Your bill is €4.00 less than your meter makes it (4.3%)." in saved
    assert "From your bill" in saved and "Go back to the estimate" in saved
    visitor = states["visitor"]
    assert "Has your bill come?" not in visitor["body"] and "dateopen" not in visitor["raw"]


def test_a_last_day_is_previewed_as_typed_and_saved_once(card_run: dict[str, Any]) -> None:
    run = card_run["dates"]

    asked = {"key": "e", "replaces": "2026-10-31"}
    assert [message.pop("type").rsplit("_", 1)[1] for message in run["wrote"]] == [
        "preview", "preview", "preview", "preview", "save",
    ]
    assert run["wrote"] == [
        {**asked, "last_day": "2026-10-31"}, {**asked, "last_day": "2026-12-24"},
        {**asked, "last_day": "2026-11-02"},
        {**asked, "last_day": "2026-11-02", "amount": 105},
        {**asked, "last_day": "2026-11-02", "amount": 105},
    ]
    assert run["refusedAs"] == "bill_end_future"
    assert (run["bill"], run["open"]) == ("2026-11-02", None)  # still on the bill, with its new day


def test_the_year_ahead_is_drawn_whole_in_every_language(card_run: dict[str, Any]) -> None:
    for language, states in card_run["year"]["shown"].items():
        for name, drawn in states.items():
            for fault in (r"undefined", r"NaN", r"\bnull\b", r"\[object", r'9"><b>'):
                assert not re.search(fault, drawn["raw"]), (language, name, fault)
            assert not GAP.search(drawn["body"]), (language, name)


def test_the_year_ahead_says_what_it_rests_on(card_run: dict[str, Any]) -> None:
    shown = {name: drawn["body"] for name, drawn in card_run["year"]["shown"]["en"].items()}

    plain = shown["plain"]
    assert "Your year ahead €1,480 over the next 12 months Likely between €1,184 and" in plain
    assert "the same days last year" in plain and "Check a fixed monthly payment" in plain
    assert "Your monthly payment" not in plain
    assert "Check a fixed monthly payment" not in shown["visitor"]
    assert "Based partly on last year" in shown["part"]
    assert "cannot see winter or summer coming" in shown["feed"]
    assert "those of the last four weeks are repeated" in shown["feed"]
    assert "once a week of energy is recorded" in shown["days"]
    assert "once the published prices are read" in shown["prices"]
    assert "Your year ahead" not in shown["load"]


def test_a_payment_is_answered_first_and_then_explained(card_run: dict[str, Any]) -> None:
    shown = {name: drawn["body"] for name, drawn in card_run["year"]["shown"]["en"].items()}

    assert (
        "Your monthly payment €90.00 a month is too little. About €122 would cover it. "
        "Balance now €9.50 in credit Expected on May 31 €210 owed from €400 owed to €40 in credit "
        "Counted from Nov 1, starting at €20.50 owed."
    ) in shown["short"]
    assert "more than you need" in shown["gaps"] and "Only 60% of the days" in shown["gaps"]
    assert "about right" in shown["right"] and "Change your payment" not in shown["right"]
    assert "settled on May 31. For the year after, about €122 a month fits." in shown["settling"]
    assert "Choose a day in the next 12 months." in shown["form"]
    assert "Stop checking" in shown["form"] and "Stop checking" not in shown["fresh"]
    assert "Fill in the amount" in shown["fresh"]
    assert "That was not saved. Try again." in shown["broken"]


def test_a_payment_is_saved_once_it_is_whole(card_run: dict[str, Any]) -> None:
    run = card_run["year"]

    opened = run["opensWith"]
    assert (opened["amount"], opened["day"], opened["settles"]) == (90, 5, "2027-05-31")
    assert opened["balance"] == ""  # left empty, the count goes on
    assert run["heldWhileOpen"] and run["closed"]
    assert run["faults"] == ["missing", "payment_settles", None]
    saved = {"type": "utility_tariffs/payment_save", "key": "e", "amount": 120, "pay_day": 5}
    assert run["paid"] == [
        {**saved, "settles": "2030-01-01"},
        {**saved, "settles": "2027-06-30", "balance": -12.5},
        {"type": "utility_tariffs/payment_remove", "key": "e"},
    ]


def test_devices_are_listed_by_cost_and_add_up_to_the_bill(card_run: dict[str, Any]) -> None:
    drawn = card_run["devices"]["en"]["open"]
    body, raw = drawn["body"], drawn["raw"]

    assert body.index("Oven") < body.index("Car") < body.index("Fridge") < body.index("Choose dev")
    assert "Idle" not in body
    assert "€20.00 100 kWh used" in body
    assert "It would have been €32.00 without solar and the battery." in body
    assert (
        "How this adds up to €40.00 Your devices €10.00 Rest of the home €10.00 "
        "Put into the battery and still there €1.50 Battery energy you sold €0.50 "
        "Standing charge and other charges €22.00 Selling paid you −€4.00 "
        "This bill so far €40.00"
    ) in body
    assert (
        "What powered it Solar 5 kWh Free Battery 5 kWh €1.00 Grid, cheaper rates 10 kWh €1.50 "
        "Grid, dearer rates 10 kWh €3.50"
    ) in body
    assert "A day 2.5 kWh, €0.50" in body
    assert "Last times it ran Nov 11, 19:05 – 20:15 1.2 kWh €0.31 A run ends" in body
    assert "Last times it ran" not in card_run["devices"]["en"]["today"]["body"]  # no run held
    assert "€15.00\nOven &lt;b&gt; €6.00" in raw  # the bar says what the open device cost


def test_paying_for_more_power_than_is_used_is_a_way_to_pay_less(card_run: dict[str, Any]) -> None:
    for language, states in card_run["spares"].items():
        for drawn in states.values():
            assert "undefined" not in drawn["raw"] and not GAP.search(drawn["body"]), language
    said = card_run["spares"]["en"]

    assert (
        "Pay for less power You pay for 5.75 kW. The most your home drew in 365 days was 3.2 kW. "
        "Each 1 kW less saves this much"
    ) in said["sensor"]["body"]
    assert "€7.50 a month" in said["sensor"]["body"]
    assert "The highest half hour in 365 days averaged 3.2 kW" in said["meter"]["body"]


def test_battery_energy_with_no_known_cost_is_said(card_run: dict[str, Any]) -> None:
    states = card_run["devices"]["en"]
    note = "kWh from the battery has no known cost and counts as free."

    assert "Battery 5 kWh Not known" in states["unseen"]["body"]
    assert f"5 {note}" in states["unseen"]["body"]  # for the device
    assert f"12.5 {note}" in states["unseen"]["body"]  # for the whole home
    assert "Battery 5 kWh €0.00" in states["rounding"]["body"]
    for quiet in ("rounding", "open", "bare"):  # too little to matter, or nothing sent
        assert note not in states[quiet]["body"], quiet


def test_each_range_names_its_bars_and_its_total(card_run: dict[str, Any]) -> None:
    states = card_run["devices"]["en"]

    assert "07:00 – 08:00: €20.00\nCar €0.00" in states["today"]["raw"]
    assert "Hour by hour" in states["today"]["body"]
    assert "Spent today €40.00" in states["today"]["body"]
    assert "Your last 2 bills €40.00" in states["rest"]["body"]
    assert "\nRest of the home €5.00" in states["rest"]["raw"]
    old = states["old"]["body"]
    assert "Some of these days still wait for a price" in old
    assert "Grid 10 kWh" in old  # a plan with one rate has no cheaper and dearer one
    assert "Reading what each device used" in states["unread"]["body"]


def test_with_no_meter_for_the_home_or_the_solar_one_is_asked_for(card_run: dict[str, Any]) -> None:
    body = card_run["devices"]["en"]["bare"]["body"]

    assert "Choose a meter for the whole home, or add your solar panels to the Energy dashboard, to count solar too." in body
    assert "Rest of the home" in body and "What powered it" in body
    assert "Choose a meter" not in card_run["devices"]["en"]["rest"]["body"]


def test_a_device_that_cost_nothing_says_why(card_run: dict[str, Any]) -> None:
    body = card_run["devices"]["en"]["bare"]["body"]

    assert "Lamp Free 4 kWh" in body
    assert "It cost nothing: it ran on solar, or on battery energy that solar filled." in body
    assert "It cost nothing" not in card_run["devices"]["en"]["rest"]["body"]


def test_the_hours_a_supplier_offered_are_listed_with_their_terms(
    card_run: dict[str, Any],
) -> None:
    drawn = card_run["offered"]["en"]
    said = drawn["body"][drawn["body"].index("Hours at another price"):]

    assert re.search(r"Now, until \d\d:\d\d Free ", said)
    assert re.search(r"tomorrow \d\d:\d\d to \d\d:\d\d 50% off", said)
    assert re.search(r", \d\d:\d\d to \d\d:\d\d Free, on the energy only", said)
    assert "€0.450" in said
    assert "Happy <b>" not in drawn["raw"]
    assert "Hours at another price" not in card_run["pages"]["en"]["prices"]["body"]
    for language, page in card_run["offered"].items():
        assert not re.search(r"[{}]|undefined|offers_", page["body"]), language


def test_the_overview_shows_the_three_that_cost_most_today(card_run: dict[str, Any]) -> None:
    body = card_run["pages"]["en"]["overview"]["body"]

    top = body[body.index("Costing most today"):]
    assert "€6.00 30 kWh Car €3.00 15 kWh Fridge €1.00 5 kWh See what each device cost" in top


def test_only_an_administrator_is_offered_the_list(card_run: dict[str, Any]) -> None:
    states = card_run["devices"]["en"]

    assert "Choose your devices" in states["none"]["body"]
    assert "What each device cost" not in states["visitor"]["body"]
    assert "Nothing is recorded for this range yet." in states["empty"]["body"]


def test_each_device_is_added_or_left_out(card_run: dict[str, Any]) -> None:
    states = card_run["devices"]["en"]
    body = states["list"]["body"]

    assert "New devices found: 1 Lamp Hall Leave out Add In your costs" in body
    assert "Oven plug, Kitchen" in body  # the device's own name, under the one in the costs
    assert "Heat pump Heating, Hot water" in body
    assert "Left out: 1" in body and "Grill" not in body
    assert "sensor." not in body  # no id until a device is opened
    assert "Grill Add" in states["several"]["body"]
    assert "Use my plan’s costs" in body


def test_an_opened_device_shows_its_sensors(card_run: dict[str, Any]) -> None:
    states = card_run["devices"]["en"]

    assert "This device has 2 energy sensors." in states["opened"]["body"]
    assert states["opened"]["raw"].count('type="checkbox"') == 2
    assert states["opened"]["raw"].count('data-name="') == 1  # a name only for the one ticked
    # Hot water sits inside the oven, so the oven cannot be put inside it.
    assert '<option value="sensor.heating"' in states["opened"]["raw"]
    assert '<option value="sensor.water"' not in states["opened"]["raw"]
    # One just emptied of ticks stays open, and one sensor needs no tick.
    assert "Nothing is ticked, so it has no cost of its own." in states["emptied"]["body"]
    assert 'type="checkbox"' not in states["emptied"]["raw"]
    assert "That was not saved. Try again." in states["emptied"]["body"]


def test_the_costs_are_offered_to_the_energy_dashboard(card_run: dict[str, Any]) -> None:
    states = card_run["devices"]["en"]

    assert "This replaces the cost chosen there now: My price." in states["replacing"]["body"]
    assert "chosen there now: €0.300 per kWh." in states["fixed"]["body"]
    assert "The Energy dashboard uses your plan’s costs." in states["settled"]["body"]
    assert "Home Assistant has no sensor yet" in states["settled"]["body"]


def test_each_press_sends_its_change(card_run: dict[str, Any]) -> None:
    changes = card_run["changes"]
    sent = [
        {k: v for k, v in row.items() if k != "type"}
        for row in changes["sent"] if row["type"].endswith("_change")
    ]

    assert sent == [
        {"change": "take", "device": "oven"},
        {"change": "leave", "device": "oven"},
        {"change": "take", "device": "sensor.lamp"},
        {"change": "add", "device": "sensor.oven_today"},
        {"change": "hide", "device": "sensor.oven"},
        {"change": "show", "device": "sensor.grill"},
        {"change": "costs", "replace": True},  # asked for once more, as a cost was chosen there
        {"change": "name", "device": "sensor.oven", "name": "Big oven"},
        {"change": "inside", "device": "sensor.heating", "inside": "sensor.oven"},
        {"change": "inside", "device": "sensor.water", "inside": "sensor.oven"},
        {"change": "inside", "device": "sensor.oven"},
        {"change": "name", "device": "sensor.oven", "name": "refused"},
    ]
    # Only one with several sensors opens when it is added.
    assert changes["opened"][:4] == [None, "oven", None, None]
    assert changes["left"] == []  # every range is read again
    assert changes["failed"] is True
    assert changes["drew"] == 1  # not under someone typing a name


def test_every_bar_has_a_value_to_show(card_run: dict[str, Any]) -> None:
    """A phone cannot show a `<title>`, so a mark carries its value for the page to show."""
    pages = card_run["pages"]["en"]

    assert all("<title>" not in page["raw"] for page in pages.values())
    assert 'data-tip="2 Nov: €5.03"' in pages["home"]["raw"].replace("Nov 2", "2 Nov")
    assert "You paid: €110.00\nSelling paid you: €10.00" in pages["bills"]["raw"]


def test_the_best_and_the_worst_day_stand_out(card_run: dict[str, Any]) -> None:
    home = card_run["pages"]["en"]["home"]

    assert [home["raw"].count(f'class="{kind}" data-tip') for kind in ("earnpale", "worst")] == [1, 1]
    assert "€5.03. The worst was" in home["body"]


def test_the_bar_over_or_under_the_pointer_is_the_one_read(card_run: dict[str, Any]) -> None:
    assert card_run["hits"] == {
        "above": "up", "below": "down", "short": "short", "gap": "short", "far": None,
    }


def test_a_tablet_has_the_larger_chart_text_only_while_its_cards_are_narrow(
    card_run: dict[str, Any],
) -> None:
    """Two cards fit beside each other from 800 wide, and have the room of a computer from 944."""
    assert card_run["sizes"] == ["phone"] * 2 + [""] * 2 + ["tablet"] * 3 + [""] * 2


def test_a_chart_has_up_to_three_round_amounts_beside_it(card_run: dict[str, Any]) -> None:
    assert card_run["lines"] == [[0.02, 0.04], [2, 4], [500, 1000, 1500]]


def test_the_bills_page_shows_each_line_and_what_selling_paid(card_run: dict[str, Any]) -> None:
    page = card_run["pages"]["en"]["bills"]

    assert "This bill is heading for | €90" in page["banner"]
    assert "less than your last bill" in page["banner"]
    assert "This bill, line by line" in page["body"]
    assert "Levy" not in page["body"]  # a line that is nothing all through is left out
    assert "Bill by bill" in page["body"]
    assert "Selling paid you" in page["body"]


def test_an_earlier_bill_says_why_it_changed_the_biggest_first(card_run: dict[str, Any]) -> None:
    body = card_run["dates"]["shown"]["en"]["list"]["body"]
    assert "Why it changed Selling paid you more −€80.00 You used less each day −€20.00" in body


def test_the_plan_page_compares_over_the_range_chosen(card_run: dict[str, Any]) -> None:
    page = card_run["pages"]["en"]["plan"]

    assert "The cheapest is €90.00 less over your last 3 bills" in page["banner"]
    assert "Winter plan on your last bill, Summer plan over 3 bills" in page["body"]
    assert "Keep the battery for the dear hours" in page["body"]
    assert "about 4.1 kWh short" in page["body"]


def test_the_plan_page_says_when_plans_are_still_being_compared(card_run: dict[str, Any]) -> None:
    waits = card_run["waits"]

    assert "once a whole bill of energy is recorded" in waits["none"]
    assert "Working out what your bills would cost" in waits["soon"]
    assert "once a whole bill" not in waits["soon"]
    assert waits["asks"] == ["soon"]  # asked again soon only while there is nothing to show


def test_the_home_page_leads_with_what_was_saved(card_run: dict[str, Any]) -> None:
    banner = card_run["pages"]["en"]["home"]["banner"]

    assert banner.startswith("Solar and the battery have saved you | €25.00 | this bill")
    assert "38% off" in banner


def test_a_price_in_steps_shows_its_steps_its_heading_and_its_days(
    card_run: dict[str, Any],
) -> None:
    body = card_run["stepped"]["body"]

    assert "Price step 1" in body
    assert "tier_1" not in body
    assert "€900" in body
    assert "This bill, day by day" in body


def test_a_budget_shows_only_once_set(card_run: dict[str, Any]) -> None:
    shown = card_run["budgets"]["en"]
    said = "Heading €10.40 over your budget of €80.00."

    assert "Set a budget for each bill" in shown["unset"] and "Heading €10.40" not in shown["unset"]
    assert "budget" not in shown["seen"].lower()
    assert said in shown["bills"] and "Change your budget" in shown["bills"]
    assert said in shown["overview"]
    assert 'value="9&quot;&gt;&lt;b&gt;"' in shown["form"]


def test_only_an_administrator_gets_the_controls_that_change_a_setting(
    card_run: dict[str, Any],
) -> None:
    admin, visitor = card_run["settings"]["admin"], card_run["settings"]["visitor"]
    ranges = re.compile(r'<button type="button" data-do="over"[^>]*>')

    assert any("disabled" not in button for button in ranges.findall(admin["plan"]))
    assert ranges.findall(visitor["plan"])  # the range is still shown
    assert all("disabled" in button for button in ranges.findall(visitor["plan"]))
    assert "More you can turn on" in admin["home"]
    assert "More you can turn on" not in visitor["home"]
    assert "Add your meter to see what you spend" in admin["needs"]
    assert visitor["needs"].strip() == ""
