"""The card of the solar energy to spare, run under node from the script."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest

from custom_components.utility_tariffs.strategy import SOLAR_FILE, TILE_FILE, WORDS_FOLDER

NODE = shutil.which("node")
HARNESS = r"""
globalThis.HTMLElement = class {};
const [, , tileFile, solarFile, words] = process.argv;
const { WORDS, Voice, esc } = await import(tileFile);
const { solarBody } = await import(solarFile);
const fs = await import("node:fs");
for (const file of fs.readdirSync(words)) WORDS[file.split(".")[0]] = JSON.parse(fs.readFileSync(`${words}/${file}`, "utf8"));
const now = Date.parse("2026-06-15T09:10:00Z");
const view = (language, solar) => {
  const voice = new Voice({ locale: { language, time_format: "24" }, config: { time_zone: "UTC" } }, { currency: "EUR" });
  return { voice, st: { now }, tile: { solar }, say: (k, v) => voice.say(k, v), text: (k, v) => esc(voice.say(k, v)), note: (k, v) => `<p>${esc(voice.say(k, v))}</p>` };
};
const half = (start, solar, spare) => ({ start, solar_kwh: solar, used_kwh: 0.2, spare_kwh: spare });
const solar = (more) => ({
  waiting: false, left_today: 3.2, tomorrow: 1.5, level: "none", advice: "use_later",
  next: { start: "2026-06-15T11:00:00+00:00", end: "2026-06-15T14:30:00+00:00", kwh: 3.2 },
  worth: { sold_for: 0.05, cheapest_to_buy: 0.2, gain_per_kwh_used: 0.15 },
  forecast: [half("2026-06-15T10:30:00+00:00", 0.4, 0), half("2026-06-15T11:00:00+00:00", 1, 0.8), half("2026-06-15T11:30:00+00:00", 0.9, 0.7)], ...more,
});
const plain = (html) => html.replace(/<svg[\s\S]*?<\/svg>/g, " ").replace(/<[^>]+>/g, " ").replace(/&#38;/g, "&").replace(/[\s\u00a0\u202f]+/g, " ").trim();
const said = (language, more) => plain(solarBody(view(language, solar(more))));
const cases = { later: {}, now: { advice: "use_now" }, sell: { advice: "sell" }, none: { advice: "none", next: null, worth: null }, waiting: { waiting: true }, tomorrow: { next: { start: "2026-06-16T11:00:00+00:00", end: "2026-06-16T14:30:00+00:00", kwh: 3 } } };
const drawn = Object.fromEntries(Object.keys(WORDS).map((language) => [language, Object.fromEntries(Object.entries(cases).map(([name, more]) => [name, said(language, more)]))]));
const html = solarBody(view("en", solar({})));
console.log(JSON.stringify({ drawn, empty: solarBody(view("en", null)), tips: [...html.matchAll(/data-tip="([^"]+)"/g)].map((m) => m[1]), noChart: solarBody(view("en", solar(cases.none))).includes("<svg") }));
"""


@pytest.fixture(scope="module")
def card(tmp_path_factory: pytest.TempPathFactory) -> Any:
    if NODE is None:
        pytest.skip("node is not installed")
    folder: Path = tmp_path_factory.mktemp("solar")
    for file in (TILE_FILE, SOLAR_FILE):
        shutil.copy(file, folder / file.name)
    (folder / "package.json").write_text('{"type":"module"}')
    (folder / "run.mjs").write_text(HARNESS)
    done = subprocess.run(
        [NODE, "run.mjs", f"./{TILE_FILE.name}", f"./{SOLAR_FILE.name}", str(WORDS_FOLDER)],
        cwd=folder, capture_output=True, text=True, check=False,
    )
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def test_the_card_says_when_to_use_what_is_to_spare_and_what_it_saves(card: Any) -> None:
    said = card["drawn"]["en"]
    assert "from 11:00 to 14:30" in said["later"]
    assert "saves €0.150" in said["later"]
    assert "Left today 3.2 kWh" in said["later"]
    assert "from tomorrow 11:00 to 14:30" in said["tomorrow"]
    assert "to spare now" in said["now"]
    assert "Selling pays" in said["sell"]
    assert said["none"].startswith("No solar to spare")
    assert "three whole days" in said["waiting"]


def test_an_hour_adds_its_half_hours(card: Any) -> None:
    assert card["tips"] == ["10:00 to 11:00: 0 kWh to spare", "11:00 to 12:00: 1.5 kWh to spare"]


def test_a_home_with_no_forecast_has_no_card_and_an_empty_forecast_no_chart(card: Any) -> None:
    assert card["empty"] == ""
    assert card["noChart"] is False


def test_every_language_fills_every_gap(card: Any) -> None:
    for language, said in card["drawn"].items():
        for name, words in said.items():
            assert not re.search(r"[{}]|undefined|solar_", words), (language, name, words)
