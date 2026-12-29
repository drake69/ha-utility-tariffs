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
    TILE_FILE,
    WORD_LANGUAGES,
    WORDS_FOLDER,
    WORDS_PATH,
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
const { WORDS, story, nearest, scale } = await import(tileFile);
const { DRAW, View, bannerWords, boards, DashboardEditor } = await import(boardFile);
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
  start, end, days: 30, whole: true, coverage: 1, total, sold, without, kwh: 200, plan: "A plan", price_changed: false,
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
  comparison: { over: 3, longest: 3, months: 1, select: "select.over", ranges: [range(1, "Winter plan"), range(3, "Summer plan")] },
  unset: [{ meter: "battery_charge", candidates: [] }],
};
const plain = (html) => html.replace(/<(style|svg)[\\s\\S]*?<\\/\\1>/g, " ").replace(/<[^>]+>/g, " ").replace(/\\s+/g, " ");
const drawn = (language, page, { over = {}, card = {}, one = tile } = {}) => {
  const hass = { locale: { language, time_format: "24" }, config: { time_zone: "UTC" }, states: { ...states, ...over }, callWS: async () => ({ days }) };
  const view = new View({ _hass: hass, config: {}, bill: null, ...card }, one, story(one, hass));
  const b = bannerWords(view, page === "one" ? "overview" : page);
  return { body: plain(DRAW[page](view)), raw: DRAW[page](view), banner: [b.lead, b.big, b.unit, plain(b.flow), b.until].join(" | ") };
};
const r2 = (v) => Math.round(v * 1000) / 1000;
const pages = {};
for (const language of Object.keys(WORDS)) for (const page of Object.keys(DRAW)) (pages[language] ??= {})[page] = drawn(language, page);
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
const looks = { classic: picked({ type }, "classic"), back: picked({ type, look: "classic" }, "new") };
const box = (left, right, top, bottom) => ({ left, right, top, bottom, width: right - left });
const boxes = [["up", box(0, 10, 50, 100)], ["down", box(0, 10, 100, 120)], ["short", box(12, 22, 99, 100)]];
const hits = { above: nearest(boxes, 5, 10), below: nearest(boxes, 5, 130), short: nearest(boxes, 17, 10), gap: nearest(boxes, 11.8, 60), far: nearest(boxes, 90, 60) };
const lines = [0.05, 5.03, 1758].map((top) => scale(top, (v) => v, (v) => `<${r2(v)}>`).match(/&lt;[^&]+/g).map((word) => Number(word.slice(4))));
console.log(JSON.stringify({ english, pages, stepped, looks, hits, lines }));
"""


@pytest.fixture(scope="module")
def card_run(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Any]:
    """The page the card draws, under node. The scripts are copied as modules node can import."""
    if NODE is None:
        pytest.skip("node is not installed")
    folder = tmp_path_factory.mktemp("card")
    (folder / "package.json").write_text('{"type": "module"}', encoding="utf-8")
    for file in (TILE_FILE, BOARD_FILE):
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


def test_the_plan_page_compares_over_the_range_chosen(card_run: dict[str, Any]) -> None:
    page = card_run["pages"]["en"]["plan"]

    assert "The cheapest is €90.00 less over your last 3 bills" in page["banner"]
    assert "Winter plan on your last bill, Summer plan over 3 bills" in page["body"]
    assert "Keep the battery for the dear hours" in page["body"]
    assert "about 4.1 kWh short" in page["body"]


def test_the_home_page_leads_with_what_was_saved(card_run: dict[str, Any]) -> None:
    banner = card_run["pages"]["en"]["home"]["banner"]

    assert banner.startswith("Solar and the battery have saved you | €25.00 | this bill")
    assert "38% off" in banner


def test_a_price_in_steps_shows_its_steps_and_no_figure_worked_out_by_the_day(
    card_run: dict[str, Any],
) -> None:
    body = card_run["stepped"]["body"]

    assert "Price step 1" in body
    assert "tier_1" not in body
    assert "Heading for" not in body
    assert "This bill, day by day" not in body
