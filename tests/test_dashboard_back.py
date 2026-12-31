"""The dashboard offers Back once a page has been left, run under node from the script itself."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from custom_components.utility_tariffs.strategy import (
    BOARD_FILE,
    DEVICES_FILE,
    POWER_FILE,
    SOLAR_FILE,
    TILE_FILE,
    USES_FILE,
    YEAR_FILE,
)

NODE = shutil.which("node")

HARNESS = r"""
globalThis.HTMLElement = class {};
globalThis.location = { pathname: "/dashboard-tariffs/electricity", search: "", hash: "" };
const entries = [null];
globalThis.history = {
  get state() { return entries.at(-1); },
  pushState(state, _, url) { entries.push(state); location.hash = url.includes("#") ? url.slice(url.indexOf("#")) : ""; },
  back() { entries.pop(); },
};
const { store } = await import("./utility-tariffs-tile.js");
const { TariffDashboard } = await import("./utility-tariffs-dashboard.js");
store.tiles = [{ key: "e", service: "electricity" }];
const element = new TariffDashboard();
Object.assign(element, { config: { tariff: "e", page: "overview" }, page: "overview", draw() {}, scrollIntoView() {} });
const press = (what, v) => element.clicked({ target: { closest: () => ({ dataset: { do: what, v } }) } });
element.read = { clear() {} };
press("page", "overview");
const same = entries.length;
press("page", "bills");
const left = { entries: entries.length, from: history.state.uttFrom, hash: location.hash };
press("goback", "");
console.log(JSON.stringify({ same, left, after: entries.length }));
"""


def test_back_returns_to_the_page_left(tmp_path: Path) -> None:
    if NODE is None:
        pytest.skip("node is not installed")
    (tmp_path / "package.json").write_text('{"type": "module"}', encoding="utf-8")
    for file in (TILE_FILE, POWER_FILE, DEVICES_FILE, SOLAR_FILE, USES_FILE, YEAR_FILE, BOARD_FILE):
        shutil.copy(file, tmp_path / file.name)
    harness = tmp_path / "run.js"
    harness.write_text(HARNESS, encoding="utf-8")

    done = subprocess.run(
        [NODE, str(harness)], capture_output=True, text=True, check=False, cwd=tmp_path
    )

    assert done.returncode == 0, done.stderr
    seen = json.loads(done.stdout.strip().splitlines()[-1])
    assert seen["same"] == 1  # the tab already open adds nothing to go back to
    assert seen["left"] == {"entries": 2, "from": "overview", "hash": "#bills"}
    assert seen["after"] == 1
