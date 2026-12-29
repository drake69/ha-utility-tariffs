"""An older tariff library still in memory asks for a restart, and does not fail the import."""

from __future__ import annotations

import sys
from collections.abc import Iterator

import pytest
import utility_tariffs_lib.tariff as library
from homeassistant.config_entries import HANDLERS, ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.helpers import issue_registry as ir
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.utility_tariffs.const import DOMAIN
from custom_components.utility_tariffs.stale_library import is_library_error

PACKAGE = "custom_components.utility_tariffs"


def _ours() -> list[str]:
    return [name for name in sys.modules if name == PACKAGE or name.startswith(f"{PACKAGE}.")]


@pytest.fixture
def _first_import() -> Iterator[None]:
    """Forget the integration's modules, as at a start, and put the same ones back after."""
    held = {name: sys.modules.pop(name) for name in _ours()}
    parent = sys.modules["custom_components"]
    flow = HANDLERS.get(DOMAIN)  # importing the config flow again registers a second class
    yield
    HANDLERS.pop(DOMAIN, None)
    if flow is not None:
        HANDLERS[DOMAIN] = flow
    for name in _ours():
        del sys.modules[name]
    sys.modules.update(held)
    parent.utility_tariffs = held[PACKAGE]  # type: ignore[attr-defined]


@pytest.mark.usefixtures("_first_import")
async def test_an_old_library_in_memory_raises_a_repair_that_asks_for_a_restart(
    hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.delattr(library, "added_day")
    entry = MockConfigEntry(domain=DOMAIN)
    entry.add_to_hass(hass)

    assert not await async_setup_component(hass, DOMAIN, {})
    await hass.async_block_till_done()

    issue = ir.async_get(hass).async_get_issue(DOMAIN, "restart_needed")
    assert issue is not None
    assert issue.translation_key == "restart_needed"
    assert not issue.is_persistent  # the restart it asks for clears it
    assert entry.state is not ConfigEntryState.LOADED
    assert "Restart Home Assistant once more" in caplog.text
    assert "Unable to import component" not in caplog.text


@pytest.mark.usefixtures("_first_import")
async def test_another_failed_import_is_not_called_an_old_library(
    hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setitem(sys.modules, f"{PACKAGE}.accountant", None)

    assert not await async_setup_component(hass, DOMAIN, {})

    assert ir.async_get(hass).async_get_issue(DOMAIN, "restart_needed") is None
    assert "Unable to import component" in caplog.text


@pytest.mark.parametrize(
    ("name", "stale"),
    [
        ("utility_tariffs_lib.tariff", True),
        ("utility_tariffs_lib.tariff.new_module", True),
        ("utility_tariffs_library", False),
        (None, False),
    ],
)
def test_only_the_tariff_library_counts(name: str | None, stale: bool) -> None:
    assert is_library_error(ImportError("cannot import name", name=name)) is stale
