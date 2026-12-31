"""What the dashboard says of each kind of device, run under node from the script itself."""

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

from custom_components.utility_tariffs.device_types import KINDS, ROLES
from custom_components.utility_tariffs.strategy import (
    BOARD_FILE,
    DEVICES_FILE,
    DEVICES_PATH,
    POWER_FILE,
    SOLAR_FILE,
    TILE_FILE,
    USES_FILE,
    WORDS_FOLDER,
    YEAR_FILE,
)
from tests.support.fuel import setup_fuel

NODE = shutil.which("node")

HARNESS = r"""
globalThis.HTMLElement = class {};
const [, , tileFile, partsFile, boardFile, words] = process.argv;
const { WORDS, Voice, story, store } = await import(tileFile);
const { liveOf, carNow, followed, relive, carsPart, warmPart, runsPart, tipsPart, saveCard, lookChoice, lookChange } = await import(partsFile);
const { devices, freshDevices, TariffDashboard, View } = await import(boardFile);
const fs = await import("node:fs");
for (const file of fs.readdirSync(words)) WORDS[file.split(".")[0]] = JSON.parse(fs.readFileSync(`${words}/${file}`, "utf8"));
const plain = (html) => html.replace(/<svg[\s\S]*?<\/svg>/g, " ").replace(/<[^>]+>/g, " ").replace(/&#38;/g, "&").replace(/[\s\u00a0\u202f]+/g, " ").trim();
const of = (state, unit, more = {}) => ({ state: String(state), attributes: { ...(unit ? { unit_of_measurement: unit } : {}), ...more } });
const states = {
  "s.charge": of(7.2, "kW"), "s.none": of(0, "W"), "s.idle": of(1.4, "W"), "s.desk": of(85, "W"), "s.gone": of("unavailable", "W"), "s.status": of("charging"), "s.waiting": of("awaiting_start"),
  "s.water": of(52, "°C"), "s.set": of(60, "°C"), "s.fridge": of(4, "°C"), "s.freezer": of(-18, "°C"), "s.hot": of(120, "°F"),
  "s.wash": of("cottons"), "s.few": of(6.6, "W"), "s.rests": of("idle"), "s.warm": of(327, "W"), "s.left": of(95, "min"), "s.over": of(0, "min"), "s.ends": of(new Date(Date.now() + 25 * 60000).toISOString()),
  "climate.hall": of("heat", null, { hvac_action: "heating", current_temperature: 20.5, temperature: 21 }),
  "s.blue": of(71, "%"), "s.red": of(64, "%"), "b.on": of("on"), "b.off": of("off"),
};
const hassIn = (language, admin = true) => ({ locale: { language, time_format: "24" }, config: { time_zone: "UTC", unit_system: { temperature: "°C" } }, states, user: { is_admin: admin }, callWS: async () => ({}), formatEntityState: (s) => ({ awaiting_start: "Awaiting start", cottons: "Cottons" }[s.state] ?? s.state) });
const hass = hassIn("en"), voice = new Voice(hass, { currency: "EUR" });
const look = (kind, shows = {}, cars = []) => ({ kind, icon: `mdi:${kind}`, shows, cars, awake: ["06:00", "23:00"] });
const car = (id, name, charging = null, plugged = null) => ({ id, name, charging, plugged });
const say = (...args) => { const live = liveOf(hass, voice, look(...args)); return live && [live.on, plain(live.words)]; };
const blue = car("s.blue", "Blue", "b.on", "b.on"), red = car("s.red", "Red", "b.off", "b.off"), waiting = car("s.red", "Red", "b.off", "b.on");
const live = {
  nothing: say("other"), charging: say("charger", { power: "s.charge", status: "s.status" }, [red, blue]), unsure: say("charger", { power: "s.charge" }, [red]),
  plugged: say("charger", { power: "s.none" }, [waiting]), waiting: say("charger", { status: "s.waiting", power: "s.none" }), empty: say("charger", { power: "s.none" }), unread: say("charger", {}, [blue]),
  water: say("water", { power: "s.none", temperature: "s.water", target: "s.set" }), fridge: say("fridge", { temperature: "s.fridge", freezer: "s.freezer", power: "s.desk" }),
  washer: say("washer", { status: "s.wash", left: "s.left", power: "s.desk" }), ends: say("dish", { left: "s.ends" }), over: say("dish", { left: "s.over", power: "s.none" }),
  heat: say("heat", { status: "climate.hall", temperature: "climate.hall", target: "climate.hall" }), standby: say("tv", { power: "s.idle" }), desk: say("desk", { power: "s.desk" }), gone: say("desk", { power: "s.gone" }), router: say("net", { power: "s.few" }), airing: say("vent", { status: "b.on", power: "s.few" }), stopped: say("fan", { status: "b.off", power: "s.few" }), nothing_much: say("net", { power: "s.idle" }),
  against: say("vent", { status: "b.off", power: "s.warm" }), socket: say("washer", { status: "b.on", power: "s.idle" }), late: say("dish", { status: "s.rests", power: "s.warm" }), switched: say("light", { status: "b.on" }), resting: say("fridge", { power: "s.none" }),
  car: plain(carNow(hass, voice, blue).words), away: plain(carNow(hass, voice, red).words), level: plain(carNow(hass, voice, car("s.red", "Red")).words),
};

const viewIn = (language, admin = true) => {
  const h = hassIn(language, admin), one = new Voice(h, { currency: "EUR" });
  return { hass: h, voice: one, card: {}, say: (k, v) => one.say(k, v), text: (k, v) => one.say(k, v), note: (k, v) => `<p>${one.say(k, v)}</p>`, clockAt: View.prototype.clockAt.bind({ voice: one }) };
};
const charger = (more = {}) => ({ id: "s.charger", name: "Charger", kwh: 100, cost: 20, look: look("charger", { power: "s.charge" }, [blue, red]), cars: [{ id: "s.blue", kwh: 60, cost: 12, driven: 400, unit: "km" }, { id: "s.red", kwh: 38, cost: 7.5, driven: 20, unit: "km" }], ...more });
const loose = charger({ cars: [{ id: "s.blue", kwh: 60, cost: 12, driven: 400, unit: "km" }, { id: "s.red", kwh: 0, cost: 0, driven: 0, unit: "km" }] });
const tank = { id: "s.tank", name: "Tank", look: look("water", { temperature: "s.water" }) };
const at = (h, m = 0) => `2026-11-14T${String(h).padStart(2, "0")}:${String(m).padStart(2, "0")}:00+00:00`;
const warm = { start: at(0), read: Array.from({ length: 24 }, (_, h) => [at(h), 42 + (h % 12)]), ran: [[at(2), at(3, 10)]] };
const run = (more) => ({ start: at(2), end: at(3, 10), kwh: 3.4, cost: 0.4, ...more });
const late = { count: 3, of: 4, paid: 2.43, saving: 1.29 };
const TIPS = [
  { kind: "other_time", ...late, at: 390, solar: false, after: false }, { kind: "other_time", ...late, at: 720, solar: true, after: false }, { kind: "other_time", ...late, at: 1380, solar: false, after: true },
  { kind: "cheapest_hours", ...late, next: at(3) }, { kind: "cheapest_hours", ...late }, { kind: "left_on", count: 2, of: 10, saving: 0.3 }, { kind: "standby", watts: 9, saving: 0.4 },
  { kind: "uses_more", percent: 40, kwh: 1.4, saving: 1 }, { kind: "uses_more", percent: null, kwh: 1.4, saving: 1 }, { kind: "before_dear", at: 480 }, { kind: "steady" }, { kind: "cheap_already" },
  { kind: "short_runs", starts: 31, minutes: 9 }, { kind: "tank_cools", degrees: 2 }, { kind: "dry_outside", from: at(10), to: at(16), each: 0.53 },
  { kind: "peak", kw: 9.8, when: at(18), other: "s.oven" }, { kind: "peak", kw: 9.8, when: at(18), other: "s.unlisted" }, { kind: "one_of_a_later_version" },
];
const kinds = Object.fromEntries(JSON.parse(process.env.KINDS));
const choices = Object.fromEntries(["status", "power", "left", "temperature", "target", "freezer"].map((role) => [role, [{ id: `s.${role}`, name: `A ${role}` }]]));
const list = { kinds, choices, cars: [{ id: "s.blue", name: "Blue", car: true }, { id: "s.van", name: "Van", car: true }, { id: "s.phone", name: "Phone", car: false }] };
const drawn = {};
for (const language of Object.keys(WORDS)) {
  const view = viewIn(language), tips = (kind) => TIPS.map((tip) => plain(tipsPart(view, { look: look(kind, { temperature: "s.water" }) }, [tip], { "s.oven": "Oven" })));
  drawn[language] = {
    cars: plain(carsPart(view, charger())), loose: plain(carsPart(view, loose)), carless: plain(carsPart(view, { look: look("charger") })), warm: plain(warmPart(view, tank, warm)),
    charges: plain(runsPart(view, charger(), [run({ car: "Blue", from: 24, to: 64 }), run({ car: null })])), heated: plain(runsPart(view, tank, [run({ from: 41, to: 60 })])), ran: plain(runsPart(view, { look: look("washer") }, [run()])),
    tips: tips("fridge"), heatTips: tips("heat"), coolTips: tips("cool"),
    save: plain(saveCard(view, [{ id: "s.dryer", name: "Dryer", ...TIPS[0] }, { id: "s.desk", name: "Desk", ...TIPS[5] }], { "s.dryer": look("dryer"), "s.desk": look("desk") })),
    choice: Object.keys(kinds).map((kind) => plain(lookChoice(view, list, { id: "s.x", name: "Thing", look: look(kind, {}, kind === "charger" ? [blue] : []) }, false))), several: plain(lookChoice(view, list, { id: "s.x", name: "Thing", look: look("washer") }, true)),
  };
}
const raw = { warm: warmPart(viewIn("en"), tank, warm), fahrenheit: plain(tipsPart(viewIn("en"), { look: look("water", { temperature: "s.hot" }) }, [TIPS[13]], {})), visitor: carsPart(viewIn("en", false), { look: look("charger") }), none: [warmPart(viewIn("en"), tank, null), runsPart(viewIn("en"), tank, []), saveCard(viewIn("en"), [], {}), saveCard(viewIn("en"), undefined, {})] };

// A line is written again where it stands.
const lineOf = (dataset) => { const row = { on: null }; return { dataset, textContent: "", row, closest: () => ({ classList: { toggle: (_, on) => { row.on = on; } } }) }; };
const lines = [lineOf({ live: "s.charger" }), lineOf({ live: "s.charger", car: "s.red" }), lineOf({ live: "s.unknown" })], looks = new Map([["s.charger", charger().look]]);
relive({ querySelectorAll: () => lines }, looks, hass, voice);
const relived = lines.map((line) => [plain(line.textContent), line.row.on]);

// Picks on the page that chooses devices, and a tap on a saving.
const sensor = () => ({ look: { awake: ["06:00", "23:00"] } }), anytime = () => ({ look: { awake: ["00:00", "00:00"] } });
const changes = {
  kind: lookChange({ kindOf: "s.x" }, "washer"), car: lookChange({ carOf: "s.x" }, "s.phone"), unpicked: lookChange({ carOf: "s.x" }, ""), reading: lookChange({ role: "power", of: "s.x" }, "s.power"), nothing: lookChange({ role: "power", of: "s.x" }, ""),
  from: lookChange({ awake: "0", of: "s.x" }, "08:00", sensor), any: lookChange({ awake: "1", of: "s.x" }, "", sensor), again: lookChange({ awake: "1", of: "s.x" }, "22:00", anytime), other: lookChange({ name: "s.x" }, "Name", sensor),
};
const tile = { key: "e", service: "electricity", title: "A plan", currency: "EUR", entities: {}, meters: {} }, sent = [], calls = [];
store.tiles = [tile];
const element = new TariffDashboard(), row = { closest: () => ({ scrollIntoView: () => calls.push("shown") }), focus: () => calls.push("focused") };
let drew = 0;
Object.assign(element, { config: { tariff: "e", page: "home" }, page: "home", dev: freshDevices(), draw() { drew += 1; }, shadowRoot: { querySelector: () => row, querySelectorAll: () => lines, activeElement: null }, looks });
element._hass = { ...hass, callWS: async ({ type, ...rest }) => { sent.push({ type, ...rest }); return { groups: [] }; } };
const now = Date.now(), held = (range, costs) => { devices.asked[`e ${range} `] = now; devices.held[`e ${range} `] = { listed: 1, costs }; };
held("bill", { devices: [{ id: "s.desk", kwh: 2 }] });
element.devClicked("devjump", "s.desk");
const jumped = [{ ...element.dev }];
element.devClicked("devjump", "s.dryer");
jumped.push({ ...element.dev });
await element.devClicked("devcar", "s.charger s.van add");
await element.devClicked("devcar", "s.charger s.blue drop");
await element.changed({ target: { dataset: { kindOf: "s.charger" }, value: "bike" } });
const before = drew;
store.refresh = async () => {}; element.ask = () => {};
lines[0].textContent = "";
element.hass = { ...element._hass, states: { ...states, "s.charge": of(3.6, "kW") } };
const followedLine = { text: plain(lines[0].textContent), drew: drew - before };
element.hass = { ...element._hass, states: { ...element._hass.states, "s.other": of(1) } };
console.log(JSON.stringify({ live, drawn, raw, relived, changes, jumped, calls, sent, followed: followed(looks), followedLine }));
"""


@pytest.fixture(scope="module")
def told(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Any]:
    """What the script says of made-up devices, in every language."""
    if NODE is None:
        pytest.skip("node is not installed")
    folder = tmp_path_factory.mktemp("devices")
    (folder / "package.json").write_text('{"type": "module"}', encoding="utf-8")
    for file in (TILE_FILE, POWER_FILE, DEVICES_FILE, SOLAR_FILE, USES_FILE, YEAR_FILE, BOARD_FILE):
        shutil.copy(file, folder / file.name)
    harness = folder / "run.js"
    harness.write_text(HARNESS, encoding="utf-8")
    kinds = [
        [name, {"icon": kind.icon, "roles": kind.roles, "awake": kind.timing.value == "awake"}]
        for name, kind in KINDS.items()
    ]
    names = [f"./{file.name}" for file in (TILE_FILE, DEVICES_FILE, BOARD_FILE)]
    done = subprocess.run(
        [NODE, str(harness), *names, str(WORDS_FOLDER)], capture_output=True, text=True,
        check=False, cwd=folder, env={"KINDS": json.dumps(kinds)},
    )
    assert done.returncode == 0, done.stderr
    found: dict[str, Any] = json.loads(done.stdout.strip().splitlines()[-1])
    return found


async def test_the_script_is_served(
    hass: HomeAssistant, hass_client: Callable[..., Any], use_store: Callable[..., Path]
) -> None:
    assert await async_setup_component(hass, "http", {})
    await setup_fuel(hass)

    script = await (await hass_client()).get(DEVICES_PATH)

    assert await script.text() == DEVICES_FILE.read_text(encoding="utf-8")


def test_every_kind_and_reading_has_its_words() -> None:
    words = json.loads((WORDS_FOLDER / "de.json").read_text("utf-8"))

    assert {f"kind_{kind}" for kind in KINDS} | {f"set_{role}" for role in ROLES} <= set(words)


def test_nothing_is_left_unsaid_in_any_language(told: dict[str, Any]) -> None:
    for language, parts in told["drawn"].items():
        text = json.dumps(parts, ensure_ascii=False)
        for wrong in ("undefined", "NaN", "{", "Invalid", "[object"):
            assert wrong not in text[1:], (language, wrong)
        assert not re.search(r"\b(kind|live|tip|set|cars|runs|save|warm)_[a-z]+", text), language


def test_a_charger_says_which_car_is_charging(told: dict[str, Any]) -> None:
    live = told["live"]

    assert live["charging"] == [True, "Charging: Blue · 7.2 kW"]
    assert live["unsure"] == [True, "Charging · 7.2 kW"]  # the only car here is not plugged in
    assert live["plugged"] == [False, "Plugged in: Red"]
    assert live["waiting"] == [False, "Awaiting start"]
    assert live["empty"] == [False, "Not charging"]
    assert live["unread"] is None  # nothing tells whether it charges
    assert (live["car"], live["away"], live["level"]) == (
        "71% · Charging", "64% · Not plugged in", "64%",
    )


def test_each_kind_says_what_matters_for_it(told: dict[str, Any]) -> None:
    live = told["live"]

    assert live["water"] == [False, "Off · water 52 °C · set to 60 °C"]
    assert live["fridge"] == [True, "4 °C · freezer −18 °C"]
    assert live["washer"] == [True, "Cottons · 1 hr 35 min left"]
    assert live["ends"] == [False, "25 min left"]
    assert live["over"] == [False, "Off"]
    assert live["heat"] == [True, "Heating · 20.5 °C · set to 21 °C"]
    assert live["standby"] == [False, "Standby · 1 W"]
    assert live["router"] == [True, "On · 7 W"]  # a router at work draws a few watts
    assert live["airing"][0] is True and "7 W" in live["airing"][1]
    assert live["stopped"][0] is False
    assert live["nothing_much"] == [False, "Standby · 1 W"]
    assert live["desk"] == [True, "On · 85 W"]
    assert live["nothing"] is None
    assert live["gone"] is None


def test_the_power_wins_over_a_switch_that_says_otherwise(told: dict[str, Any]) -> None:
    live = told["live"]

    assert live["against"] == [True, "On · 327 W"]
    assert live["socket"] == [False, "Standby · 1 W"]  # its plug is on, the machine is not
    assert live["late"] == [True, "On · 327 W"]
    assert live["switched"] == [True, "On"]  # nothing measures it
    assert live["resting"] == [False, "Standby"]


def test_the_cars_share_what_the_charger_cost(told: dict[str, Any]) -> None:
    english = told["drawn"]["en"]

    assert "Blue 71% · Charging €3.00 for each 100 km €12.00 60 kWh" in english["cars"]
    assert "Red 64% · Not plugged in €7.50 38 kWh" in english["cars"]  # 20 km says nothing
    assert "Not known which car 2 kWh €0.50" in english["cars"]
    # With much of the energy in no car we know, a cost for 100 km would be too low.
    assert "for each 100" not in english["loose"]
    assert "Not known which car 40 kWh €8.00" in english["loose"]
    assert "Add your cars" in english["carless"]
    assert told["raw"]["visitor"] == ""  # only an administrator can add one


def test_the_water_is_drawn_through_the_day(told: dict[str, Any]) -> None:
    chart = told["raw"]["warm"]

    assert "Water temperature today, 42\u00a0°C to 53\u00a0°C" in chart
    assert 'data-tip="02:00, 44\u00a0°C"' in chart
    assert chart.count('class="heated"') == 1
    assert told["raw"]["none"] == ["", "", "", ""]


def test_a_run_says_whose_or_how_warm(told: dict[str, Any]) -> None:
    english = told["drawn"]["en"]

    assert english["charges"].startswith(
        "Last charges Nov 14, 02:00 – 03:10 Blue · 24% to 64% · 3.4 kWh €0.40 "
        "Nov 14, 02:00 – 03:10 Not known which car · 3.4 kWh €0.40 Each run, on average €0.40"
    )
    assert "Last times it heated Nov 14, 02:00 – 03:10 41 °C to 60 °C · 3.4" in english["heated"]
    assert "on average" not in english["ran"]  # one run has no average


def test_the_advice_says_what_to_do_and_why(told: dict[str, Any]) -> None:
    english, late = told["drawn"]["en"], (
        "3 of the last 4 runs were at a dearer time. They cost €2.43, and would have cost €1.29 less."
    )
    tips = english["tips"]

    assert tips[0] == f"Start it at about 06:30 {late}"
    assert tips[1] == f"Start it at about 12:00 {late} Your own solar is often spare then."
    assert tips[2] == f"Start charging after 23:00 {late}"
    assert tips[3].endswith("The next good time to start is Saturday at 03:00.")
    assert tips[4].endswith("less.")
    assert "2 of the last 10 nights. That cost €0.30." in tips[5]
    assert "1.4 kWh a day in the last week, 40% more" in tips[7] and "worn seal" in tips[7]
    assert "almost nothing" in tips[8]
    assert english["heatTips"][9].startswith("Warm the home a little before 08:00")
    assert english["coolTips"][9].startswith("Cool the home a little before 08:00")
    assert "flow temperature" in english["heatTips"][12]
    assert "flow temperature" not in english["coolTips"][12]
    assert "about 2 °C an hour" in tips[13]
    assert "about 3.6 °F an hour" in told["raw"]["fahrenheit"]
    assert tips[14].startswith("Dry the washing outside on Saturday No rain is forecast from 10:00")
    assert tips[15].startswith("Don’t run it at the same time as Oven")
    assert tips[16:] == ["", ""]  # a device not on the page, and advice this page does not know


def test_the_savings_are_listed_with_their_sum(told: dict[str, Any]) -> None:
    save = told["drawn"]["en"]["save"]

    assert "you could have saved about €1.59." in save
    assert "Dryer Start it at about 06:30 €1.29 Desk Turn it off at night €0.30" in save
    assert "hours you are likely up" in save


def test_what_can_be_chosen_fits_the_kind(told: dict[str, Any]) -> None:
    english = told["drawn"]["en"]
    choice = dict(zip(KINDS, english["choice"], strict=True))

    assert "Blue Take away Van Found in your home Add" in choice["charger"]
    assert "Choose one Phone" in choice["charger"]
    assert "Suggest times between From Any time" in choice["dryer"]
    assert "Suggest times" not in choice["fridge"]
    assert "Freezer temperature Nothing A freezer" in choice["fridge"]
    assert "What is Thing?" in english["several"] and "Also show with Thing" in english["several"]


def test_a_pick_is_sent_as_one_change(told: dict[str, Any]) -> None:
    thing = {"device": "s.x"}
    assert told["changes"] == {
        "kind": {"change": "kind", **thing, "kind": "washer"},
        "car": {"change": "car", **thing, "entity": "s.phone"},
        "unpicked": None,
        "reading": {"change": "reading", **thing, "role": "power", "entity": "s.power"},
        "nothing": {"change": "reading", **thing, "role": "power"},
        "from": {"change": "awake", **thing, "awake": ["08:00", "23:00"]},
        "any": {"change": "awake", **thing, "awake": ["00:00", "00:00"]},
        "again": {"change": "awake", **thing, "awake": ["06:00", "22:00"]},
        "other": None,
    }
    changed = [row for row in told["sent"] if row["type"].endswith("devices_change")]
    assert [(row["change"], row.get("entity"), row.get("here")) for row in changed] == [
        ("car", "s.van", True), ("car", "s.blue", False), ("kind", None, None),
    ]


def test_a_saving_opens_its_device(told: dict[str, Any]) -> None:
    here, elsewhere = told["jumped"]

    assert (here["open"], here["range"], here["all"]) == ("s.desk", "bill", True)
    # It used nothing in this bill yet, so the week is shown.
    assert (elsewhere["open"], elsewhere["range"]) == ("s.dryer", "week")
    assert told["calls"][:2] == ["shown", "focused"]


def test_a_reading_that_moves_changes_its_line_alone(told: dict[str, Any]) -> None:
    assert told["relived"] == [
        ["Charging: Blue · 7.2 kW", True], ["64% · Not plugged in", False], ["", None],
    ]
    assert set(told["followed"]) == {"s.charge", "s.blue", "s.red", "b.on", "b.off"}
    assert told["followedLine"] == {"text": "Charging: Blue · 3.6 kW", "drew": 0}
