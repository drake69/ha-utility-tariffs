"""What the page of a water, gas or oil tariff says of its use, run under node from the script."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from typing import Any

import pytest

from custom_components.utility_tariffs.strategy import (
    BOARD_FILE,
    DEVICES_FILE,
    POWER_FILE,
    SOLAR_FILE,
    TILE_FILE,
    USES_FILE,
    WORDS_FOLDER,
    YEAR_FILE,
)
from custom_components.utility_tariffs.use_setup import ROLES

NODE = shutil.which("node")

HARNESS = r"""
globalThis.HTMLElement = class {};
const [, , tileFile, usesFile, boardFile, words] = process.argv;
const { WORDS, Voice, store } = await import(tileFile);
const { usesColumn, useChange } = await import(usesFile);
const { devices, freshDevices, freshDates, TariffDashboard, View } = await import(boardFile);
const fs = await import("node:fs");
for (const file of fs.readdirSync(words)) WORDS[file.split(".")[0]] = JSON.parse(fs.readFileSync(`${words}/${file}`, "utf8"));
const plain = (html) => html.replace(/<[^>]+>/g, " ").replace(/&#38;/g, "&").replace(/[\s\u00a0\u202f]+/g, " ").trim();
const states = { "b.on": { state: "on", attributes: {} }, "b.off": { state: "off", attributes: {} }, "b.gone": { state: "unavailable", attributes: {} }, "climate.hall": { state: "heat", attributes: { hvac_action: "heating" } }, "climate.rest": { state: "heat", attributes: { hvac_action: "idle" } } };
const viewIn = (language, degree = "°C") => {
  const hass = { locale: { language, time_format: "24" }, config: { time_zone: "UTC", unit_system: { temperature: degree } }, states, user: { is_admin: true } }, voice = new Voice(hass, { currency: "EUR" });
  return { hass, voice, card: {}, say: (k, v) => voice.say(k, v), text: (k, v) => voice.say(k, v), note: (k, v) => `<p>${voice.say(k, v)}</p>`, clockAt: View.prototype.clockAt.bind({ voice }) };
};
const ROLES = JSON.parse(process.env.ROLES);
const found = (use, more = {}) => ({ use, unit: { water: "m³", gas: "kWh", tank: "L", heat: "kWh" }[use], days: 10, parts: [], tank: null, tips: [], setup: { now: {}, roles: ROLES[use] }, ...more });
const part = (id, used, cost, more = {}) => ({ id, used, cost, ...more });
const water = found("water", { parts: [part("s.shower", 1.2, 4.1, { name: "Shower & bath", icon: "mdi:shower-head", times: 24, each: 50 }), part("s.garden", 0.4, 1.3, { name: "Garden", icon: "mdi:sprinkler-variant", times: 1, each: 9.4 }), part("s.wc", 0.2, 0.7, { name: "Toilet", icon: "mdi:toilet", times: 0, each: null }), part("rest", 11.9, 38)], tips: [{ kind: "never_stops", litres: 12, nights: 4, month: 25.92 }] });
const burned = [part("heating", 210, 21, { entity: "b.on" }), part("hot_water", 40, 4, { entity: "b.off" }), part("rest", 8, 0.8, { entity: null })];
const gas = found("gas", { parts: burned, tips: [{ kind: "lower_flow", flow: 75, to: 65, tank: true }, { kind: "lower_flow", flow: 75, to: 60, tank: false }, { kind: "electric_cheaper", boiler: 0.12, electric: 0.08, efficiency: 85 }, { kind: "boiler_cheaper", boiler: 0.12, electric: 0.3, efficiency: 85 }, { kind: "more_for_weather", percent: 20, days: 14 }, { kind: "less_for_weather", percent: 15, days: 14 }, { kind: "one_of_a_later_version" }] });
const level = (more) => ({ amount: 790, percent: 79, a_day: 10.25, days: 79, order_in: 65, ...more });
const tank = found("tank", { parts: burned, tank: level(), tips: [{ kind: "tank_falls", amount: 31.5, count: 3 }] });
const choices = { tank: [{ id: "s.oil", name: "Oil tank" }], heating: [{ id: "b.on", name: "Boiler: Heating" }], hot_water: [], flow: [], outside: [] };
const columns = (view, one, admin = false, more = {}) => usesColumn(view, one, { admin, choices: null, failed: false, ...more }).map(plain);
const drawn = {};
for (const language of Object.keys(WORDS)) {
  const view = viewIn(language);
  drawn[language] = {
    water: columns(view, water, true), bare: columns(view, found("water"), true), visitor: columns(view, found("water")), today: columns(view, { ...water, days: 1 }),
    gas: columns(view, gas, true), tank: columns(view, tank, true, { choices }), heat: columns(view, found("heat", { parts: burned }), true, { choices, failed: true }),
    soon: columns(view, found("tank", { tank: level({ days: 40, order_in: 26 }) })), now: columns(view, found("tank", { tank: level({ days: 9, order_in: 0 }) })),
    share: columns(view, found("tank", { tank: level({ amount: null, a_day: null }) })), litres: columns(view, found("tank", { tank: level({ percent: null, days: null, a_day: null, order_in: null }) })),
  };
}
const on = (entity) => columns(viewIn("en"), found("gas", { parts: [part("heating", 1, 1, { entity })] }))[1];
const live = { on: on("b.on"), hall: on("climate.hall"), rest: on("climate.rest"), gone: on("b.gone"), missing: on("b.missing") };
const chosen = usesColumn(viewIn("en"), found("tank", { setup: { now: { tank: "s.oil", stored: "yes", capacity: 1200 }, roles: ROLES.tank } }), { admin: true, choices, failed: false })[3];
const changes = { entity: useChange("tank", "s.oil"), none: useChange("tank", ""), stored: useChange("stored", "yes"), unsure: useChange("stored", ""), capacity: useChange("capacity", "1200") };

// The page asks for it, keeps a pick and is not drawn again under someone picking.
const tile = { key: "g", service: "gas", title: "A plan", currency: "EUR", entities: {}, meters: {} }, sent = [];
store.tiles = [tile];
const element = new TariffDashboard();
let drew = 0, active = null;
Object.assign(element, { config: { tariff: "g", page: "one" }, page: "one", dev: freshDevices(), dates: freshDates(), draw() { drew += 1; }, shadowRoot: { get activeElement() { return active; }, querySelector: () => null, querySelectorAll: () => [] } });
element._hass = { ...viewIn("en").hass, callWS: async (message) => { sent.push(message); if (message.capacity === -1) throw new Error("no"); return gas; } };
console.error = () => {};
await element.changed({ target: { dataset: { use: "heating" }, value: "b.on" } });
const held = devices.uses(element._hass, "g").use;
await element.changed({ target: { dataset: { use: "capacity" }, value: "-1" } });
const failed = element.useFailed, before = drew;
active = { matches: (what) => what.includes("select") };
element.redraw();
const typed = drew - before;
active = null;
element.redraw();
const rested = drew - before;
element.folded({ target: { dataset: { key: "uses" }, open: true } });
element.folded({ target: { dataset: { key: "uses" }, open: true } });
const unfolded = drew - before - rested;
console.log(JSON.stringify({ drawn, live, chosen, changes, sent, held, failed, typed, rested, unfolded, fahrenheit: columns(viewIn("en", "°F"), gas)[2] }));
"""


@pytest.fixture(scope="module")
def told(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Any]:
    """What the script says of made-up use, in every language."""
    if NODE is None:
        pytest.skip("node is not installed")
    folder = tmp_path_factory.mktemp("uses")
    (folder / "package.json").write_text('{"type": "module"}', encoding="utf-8")
    for file in (TILE_FILE, POWER_FILE, DEVICES_FILE, SOLAR_FILE, USES_FILE, YEAR_FILE, BOARD_FILE):
        shutil.copy(file, folder / file.name)
    harness = folder / "run.js"
    harness.write_text(HARNESS, encoding="utf-8")
    names = [f"./{file.name}" for file in (TILE_FILE, USES_FILE, BOARD_FILE)]
    done = subprocess.run(
        [NODE, str(harness), *names, str(WORDS_FOLDER)], capture_output=True, text=True,
        check=False, cwd=folder, env={"ROLES": json.dumps(ROLES)},
    )
    assert done.returncode == 0, done.stderr
    found: dict[str, Any] = json.loads(done.stdout.strip().splitlines()[-1])
    return found


def test_nothing_is_left_unsaid_in_any_language(told: dict[str, Any]) -> None:
    for language, parts in told["drawn"].items():
        for name, cards in parts.items():
            text = " ".join(cards)
            for wrong in ("undefined", "NaN", "{", "null", "[object"):
                assert wrong not in text, (language, name, wrong)
            assert not re.search(r"\b(use|uses|uset|tank|less|setup)_[a-z]+", text), (language, name)


def test_each_water_device_says_what_it_took(told: dict[str, Any]) -> None:
    tank, uses, less, setup = told["drawn"]["en"]["water"]

    assert uses.startswith("What used your water The last 10 days Shower &amp; bath")
    assert "24 times, 50 L each on average €4.10 1,200 L" in uses
    assert "Garden Once, 9.4 L €1.30 400 L" in uses
    assert "Toilet €0.70 200 L" in uses
    assert "Rest of the home" in uses and "€38.00 11.9 m³" in uses
    assert "Add it as a water device" in uses
    assert "At least 12 L an hour ran from 01:00 to 05:00, 4 nights in a row." in less
    assert "about €25.92 a month" in less
    assert (tank, setup) == ("", "")
    assert "today" in told["drawn"]["en"]["today"][1].casefold()


def test_a_home_with_no_water_devices_is_told_how_to_add_one(told: dict[str, Any]) -> None:
    english = told["drawn"]["en"]

    assert "Add it as a water device" in english["bare"][1]
    assert english["visitor"] == ["", "", "", ""]  # a visitor cannot add one


def test_heating_and_hot_water_are_told_apart(told: dict[str, Any]) -> None:
    uses = told["drawn"]["en"]["gas"][1]

    assert "Heating On now €21.00 210 kWh Hot water Off now €4.00 40 kWh" in uses
    assert "Everything else Cooking" in uses
    live = told["live"]
    assert "On now" in live["on"] and "On now" in live["hall"]
    assert "Off now" in live["rest"]
    assert "now" not in live["gone"] + live["missing"]


def test_the_advice_says_what_to_do_and_why(told: dict[str, Any]) -> None:
    less = told["drawn"]["en"]["gas"][2]

    assert "Turn the heating’s flow down from 75 °C to 65 °C" in less
    assert "from 75 °C to 60 °C" in less
    assert less.count("hot enough to be safe") == 1  # only where a tank may be filled
    assert "about €0.080 from an electric heater" in less and "85% efficient" in less
    assert "20% more than the weather explains" in less and "15% less than" in less
    assert "from 167 °F to 149 °F" in told["fahrenheit"]


def test_a_tank_says_how_long_it_lasts_and_when_to_order(told: dict[str, Any]) -> None:
    english = told["drawn"]["en"]

    assert english["tank"][0].startswith("Your tank 790 L left 79% of the tank Days left")
    assert "about 79" in english["tank"][0]
    assert "32 L in total, on 3 occasions" in english["tank"][2]
    assert "Order" not in english["tank"][2]  # not for two months
    assert english["soon"][2].startswith("Ways to use less Order in about 26 days")
    assert english["now"][2].startswith("Ways to use less Order now Days left: about 9.")
    assert english["share"][0].startswith("Your tank 79% of the tank Days left")
    assert "after about a week of readings" in english["litres"][0]


def test_an_administrator_sets_up_the_boiler_and_the_tank(told: dict[str, Any]) -> None:
    english, chosen = told["drawn"]["en"], told["chosen"]

    assert english["gas"][3].startswith("Set up your boiler")
    assert "Level of the tank Nothing Oil tank" in english["tank"][3]
    assert "What the full tank holds, in L" in english["tank"][3]
    assert "Level of the tank" not in english["heat"][3]
    assert english["soon"][3] == ""  # a visitor
    assert re.search(r'value="s.oil"\s+selected', chosen)
    assert re.search(r'value="yes"\s+selected', chosen)
    assert 'value="1200"' in chosen


def test_a_pick_is_sent_as_one_change(told: dict[str, Any]) -> None:
    assert told["changes"] == {
        "entity": {"role": "tank", "entity": "s.oil"}, "none": {"role": "tank"},
        "stored": {"role": "stored", "stored": "yes"}, "unsure": {"role": "stored"},
        "capacity": {"role": "capacity", "capacity": 1200},
    }
    assert told["sent"] == [
        {"type": "utility_tariffs/uses_change", "key": "g", "role": "heating", "entity": "b.on"},
        {"type": "utility_tariffs/uses_change", "key": "g", "role": "capacity", "capacity": -1},
    ]
    assert (told["held"], told["failed"]) == ("gas", True)


def test_the_page_is_left_alone_while_someone_picks(told: dict[str, Any]) -> None:
    assert (told["typed"], told["rested"], told["unfolded"]) == (0, 1, 1)
