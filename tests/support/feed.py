"""A tariff on a half-hourly price feed, and the feed's day files."""

from __future__ import annotations

from datetime import date, timedelta

import pytest
from homeassistant.core import HomeAssistant
from utility_tariffs_lib.tariffstore import AsyncMemoryCache, AsyncPriceStore, prices

from custom_components.utility_tariffs import coordinator
from custom_components.utility_tariffs.helper.store_access import PriceStoreAccess
from tests.helpers import async_reader
from tests.support.fuel import DATA

AGILE_BILL = {"total": {
    "kind": "tax", "name": "VAT", "mode": "included", "percent": "$country.vat_percent",
    "of": {"kind": "sum", "of": {
        "energy": {"kind": "series_energy", "series": "octopus_agile"},
        "standing": {"kind": "per_day"}}}}}
FEED = {**DATA, "tariff": "agile", "area": "all", "name": "P Agile"}


def day_prices(day: date) -> list[str]:
    """0.10 from 00:00 to 06:00, 0.40 from 16:00 to 19:00, else 0.25. The day the clocks go back
    (25 October) has two more half hours, as a real feed would."""
    extra = ["0.25"] * 2 if day == date(2026, 10, 25) else []
    return ["0.10"] * 12 + ["0.25"] * 20 + ["0.40"] * 6 + ["0.25"] * 10 + extra


def day_file(day: date, minutes: int = 30, listed: list[str] | None = None) -> bytes:
    return prices.dumps_day({
        "schema": 1, "feed": "octopus-agile", "area": "all", "date": day.isoformat(),
        "timezone": "Europe/Dublin", "interval_minutes": minutes,
        "prices": listed or day_prices(day)}).encode()


class Feed:
    """The day files a price feed holds, which a test can add to as time passes."""

    def __init__(self, hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch) -> None:
        self.days: dict[str, bytes] = {}

        def read(path: str) -> bytes:
            try:
                return self.days[path]
            except KeyError:
                raise OSError("404") from None

        access = PriceStoreAccess(hass, AsyncPriceStore(async_reader(read), AsyncMemoryCache()))
        monkeypatch.setattr(coordinator, "price_access", lambda _hass, _service="electricity": access)

    def publish(
        self, first: date, last: date, minutes: int = 30, listed: list[str] | None = None
    ) -> None:
        day = first
        while day <= last:
            self.days[prices.day_path("IE", "octopus-agile", "all", day)] = day_file(
                day, minutes, listed
            )
            day += timedelta(days=1)
