"""A price change inside a bill reaches the saving, the cheap share and the bill check."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.core import HomeAssistant
from utility_tariffs_lib.tariff import SlotEnergy

from custom_components.utility_tariffs.const import (
    CONF_HOUSE_ENERGY,
    CONF_IMPORT_ENERGY,
    CONF_MANUAL,
    DOMAIN,
)
from custom_components.utility_tariffs.priced import daily_saving_now
from tests.support.fuel import DATA, NOON, coordinator_of, setup_fuel
from tests.support.manual import BASE
from tests.support.meters import HOUSE, METER, set_meter

RATES = {
    **BASE, "timezone": "Europe/Dublin", "bill_start_day": 1, "standing_charge": 0.0,
    "levy": 0.0, "vat_rate": 0.0, "export_rate": 0.0, "base_rate": 0.30, "periods": [],
}
NIGHT = {"name": "Night", "start": "00:00", "end": "06:00", "rate": 0.10}


async def _home(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, before: dict[str, Any],
    since_8_november: dict[str, Any],
) -> Any:
    """1 kWh bought and 2 used in every hour of 1 to 13 November."""
    freezer.move_to(NOON)
    set_meter(hass, METER, 100.0)
    set_meter(hass, HOUSE, 100.0)
    change = {"from": "2026-11-08", "rates": since_8_november}
    data = {**DATA, CONF_MANUAL: before, "rate_changes": [change]}
    options = {CONF_IMPORT_ENERGY: METER, CONF_HOUSE_ENERGY: HOUSE}
    entry = await setup_fuel(hass, data, options=options)
    start = datetime(2026, 11, 1, tzinfo=timezone.utc)
    while start < datetime(2026, 11, 14, tzinfo=timezone.utc):
        energy = SlotEnergy(flows={"import": 0.5}, loads={"house": 1.0})
        end = start + timedelta(minutes=30)
        coordinator_of(entry).accountant.store.record(energy, start, end)
        start = end
    coordinator_of(entry).async_update_listeners()
    await hass.async_block_till_done()
    return entry


async def test_the_saving_uses_the_prices_of_each_day(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, use_store: Callable[..., Path]
) -> None:
    entry = await _home(hass, freezer, RATES, {**RATES, "base_rate": 0.60})

    saving = hass.states.get("sensor.electricity_tariff_savings_this_bill_period")

    assert float(saving.state) == pytest.approx(24 * (7 * 0.30 + 6 * 0.60))
    days = daily_saving_now(coordinator_of(entry))
    assert (days[0]["saved"], days[-1]["saved"]) == pytest.approx((7.2, 14.4))


async def test_the_cheap_share_uses_the_bands_of_each_day(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, use_store: Callable[..., Path]
) -> None:
    """A night price only from 8 November, so only those nights are cheap."""
    await _home(hass, freezer, RATES, {**RATES, "periods": [NIGHT]})

    share = hass.states.get("sensor.electricity_tariff_cheap_electricity_used_this_bill_period")

    assert share.attributes["cheap_kwh"] == pytest.approx(6 * 6.0)
    assert share.attributes["imported_kwh"] == pytest.approx(13 * 24.0)


async def test_a_bill_is_checked_at_the_prices_of_each_day(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, use_store: Callable[..., Path]
) -> None:
    entry = await _home(hass, freezer, RATES, {**RATES, "base_rate": 0.60})

    reply = await hass.services.async_call(
        DOMAIN, "check_bill",
        {"config_entry_id": entry.entry_id, "first_day": "2026-11-01", "last_day": "2026-11-13",
         "amount": 140},
        blocking=True, return_response=True,
    )

    assert reply["metered"] == pytest.approx(24 * (7 * 0.30 + 6 * 0.60))
