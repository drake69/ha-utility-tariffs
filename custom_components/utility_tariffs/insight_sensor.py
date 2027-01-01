"""How the home uses electricity and where it could pay less, from the last four weeks recorded.

Each sensor reads the half-hourly history, so a new plan shows them once a week of it is held.
A tariff priced from a feed has no bands to read a past price from, so they stay unknown there.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity, SensorStateClass
from homeassistant.util import dt as dt_util
from utility_tariffs_lib.tariff import DateRange, TariffDefinition, standing_charge_per_day

from .coordinator import TariffCoordinator
from .entity import TariffEntity
from .forecast import price_by_band
from .insights import (
    LEAST,
    MIN_DAYS,
    MONTH_DAYS,
    Rates,
    Saving,
    Slot,
    always_on_by_hour,
    always_on_kw,
    average_price,
    dearest_hour,
    is_dear,
    recorded_days,
    savings_of,
    slots_of,
    solar_limit,
    sources_of,
    spend_summary,
    week_costs,
)
from .pair_bands import bands_now, bands_of, revisions_met
from .priced import bill_now
from .spare_load import spare_load
from .units import shown_unit

WINDOW_DAYS = 28  # whole weeks, so every weekday counts the same
RECENT_DAYS = 14  # the days of use listed for a chart


@dataclass(frozen=True)
class Recent:
    """The recorded days of the last four weeks, each as its half hours, and their prices."""

    days: list[list[Slot]]
    rates: Rates
    solar_limits: list[float | None]  # the most solar each day can have used, None unknown

    @property
    def slots(self) -> list[Slot]:
        return [slot for day in self.days for slot in day]


def recent(coordinator: TariffCoordinator) -> Recent | None:
    """The last four weeks before today, or None with no meter, a feed, or too few days."""
    accountant, data = coordinator.accountant, coordinator.data
    if accountant is None or data.on_a_feed:
        return None
    today = dt_util.now().astimezone(data.definition.timezone).date()
    bands = bands_now(data, today)
    if not bands.prices:
        return None
    rates = Rates({band: float(price) for band, price in bands.prices.items()}, bands.band_of)
    held = accountant.store.history.between(
        today - timedelta(days=WINDOW_DAYS), today - timedelta(days=1)
    )
    kept = recorded_days(held)
    days = [slots_of(day, rates) for day in kept]
    limits = [solar_limit(day) for day in kept]
    return Recent(days, rates, limits) if len(days) >= MIN_DAYS else None


@dataclass(frozen=True)
class Ways:
    """The ways to pay less, the biggest first, and how many days they were found in."""

    savings: list[Saving]
    days: int


def ways_to_save(coordinator: TariffCoordinator) -> Ways | None:
    """Every way to pay less, or None when too little is recorded to say.

    A plan on a price feed has no bands, so only what it pays for spare power can be told there."""
    return coordinator.once("ways", lambda: _ways(coordinator))


def _ways(coordinator: TariffCoordinator) -> Ways | None:
    found = coordinator.once("recent", lambda: recent(coordinator))
    savings = None if found is None else savings_of(found.days, found.rates)
    spare = spare_load(coordinator, dt_util.now())
    if spare is not None and spare.amount >= LEAST:
        days = int(spare.detail["days"]) if found is None else len(found.days)
        return Ways(sorted([*(savings or ()), spare], key=lambda saving: -saving.amount), days)
    return None if found is None or savings is None else Ways(savings, len(found.days))


class _InsightSensor(TariffEntity, SensorEntity):
    """A sensor worked out once for each refresh, because it reads four weeks of half hours."""

    def __init__(self, coordinator: TariffCoordinator, key: str) -> None:
        super().__init__(coordinator, key)
        self._attr_translation_key = key

    def _read(self) -> Recent | None:
        return self.coordinator.once("recent", lambda: recent(self.coordinator))


class PossibleSavingSensor(_InsightSensor):
    """What the ways to pay less found in the last four weeks are worth together, for a month."""

    _attr_device_class = SensorDeviceClass.MONETARY
    _attr_suggested_display_precision = 2
    _unrecorded_attributes = frozenset({"ways"})

    def __init__(self, coordinator: TariffCoordinator) -> None:
        super().__init__(coordinator, "possible_saving")
        self._attr_native_unit_of_measurement = coordinator.data.definition.currency

    @property
    def native_value(self) -> float | None:
        ways = ways_to_save(self.coordinator)
        return None if ways is None else round(sum(s.amount for s in ways.savings), 2)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        ways = ways_to_save(self.coordinator)
        if ways is None:
            return None
        return {
            "days": ways.days,
            "per_days": MONTH_DAYS,
            "ways": [
                {"kind": s.kind, "amount": round(s.amount, 2), **s.detail} for s in ways.savings
            ],
        }


class UnitCostSensor(_InsightSensor):
    """What each kWh the home used this bill period cost: the bill over the energy used."""

    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_suggested_display_precision = 3
    _unrecorded_attributes = frozenset(
        {"week", "dear_week", "spend", "always_on_hours", "daily_use"}
    )

    def __init__(self, coordinator: TariffCoordinator) -> None:
        super().__init__(coordinator, "unit_cost")
        currency = coordinator.data.definition.currency
        unit = shown_unit(coordinator.data.definition.unit)
        self._attr_native_unit_of_measurement = f"{currency}/{unit}"

    @property
    def native_value(self) -> float | None:
        accountant = self.coordinator.accountant
        if accountant is None:
            return None
        history = accountant.store.history
        bill = bill_now(self.coordinator)
        if bill is None:
            return None
        first = bill.priced_from or bill.first_day
        used = sum(day.total("house") for day in history.between(first, bill.through))
        return round(float(bill.priced.total) / used, 4) if used > 0 else None

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        found = self._read()
        if found is None:
            return None
        slots = found.slots
        base = always_on_kw(slots)
        if base is None:
            return None
        week = week_costs(found.days)
        dear = week_costs(found.days, is_dear)
        daily = [round(sum(slot.house for slot in day), 2) for day in found.days]
        return {
            "days": len(found.days),
            "daily_kwh": round(sum(daily) / len(daily), 1),
            "always_on_w": round(base * 1000),
            "always_on_cost": round(base * 24 * MONTH_DAYS * average_price(slots), 2),
            "dearest_import_price": max(found.rates.prices.values()),
            "sources": sources_of(found.days, found.solar_limits).shares(),
            "always_on_hours": always_on_by_hour(slots),
            "dearest_hour": dearest_hour(week),
            "dear_hour": dearest_hour(dear),
            "week": week,
            "dear_week": dear,
            "spend": spend_summary(week, dear),
            "daily_use": daily[-RECENT_DAYS:],
        }


class TariffHistorySensor(TariffEntity, SensorEntity):
    """How many times the store holds the plan's prices changing, with each set of prices."""

    _attr_translation_key = "tariff_history"
    _attr_state_class = SensorStateClass.MEASUREMENT
    _unrecorded_attributes = frozenset({"revisions", "changes"})

    def __init__(self, coordinator: TariffCoordinator) -> None:
        super().__init__(coordinator, "tariff_history")

    def _sets(self) -> list[tuple[date, tuple[TariffDefinition, ...]]]:
        """Each day the prices changed, with the plan's prices or those of both plans of a pair."""
        data = self.coordinator.data
        if data.pair is None:
            return [(revision.first_day, (revision.definition,)) for revision in data.history]
        return [*revisions_met(data.history, data.pair.history)]

    def _rows(self) -> list[dict[str, Any]]:
        """Each set of prices with the day it started. A revision that moved no price is not one."""
        return self.coordinator.once("tariff_history", self._work_out)

    def _work_out(self) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        for first_day, plans in self._sets():
            bands = bands_of(
                plans, self.coordinator.data.is_holiday, DateRange(first_day, first_day)
            )
            prices = {
                "import_prices": price_by_band(bands.prices),
                "standing_charge": float(sum(map(standing_charge_per_day, plans))),
            }
            if rows and all(rows[-1][key] == value for key, value in prices.items()):
                continue
            rows.append({"from": first_day.isoformat(), **prices})
        return rows

    @property
    def native_value(self) -> int | None:
        rows = self._rows()
        return max(len(rows) - 1, 0) if rows else None

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        rows = self._rows()
        if not rows:
            return None
        count = len(rows) - 1
        labels = self.coordinator.labels
        return {
            "revisions": rows,
            "changes": _changes(rows),
            "standing": (
                labels.text("on_record", count=count) if count else labels.text("none_on_record")
            ),
        }


def _changes(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Each price that moved between one set of prices and the next, the newest first."""
    found = []
    for before, after in zip(rows, rows[1:], strict=False):
        old = {**before["import_prices"], "standing_charge": before["standing_charge"]}
        new = {**after["import_prices"], "standing_charge": after["standing_charge"]}
        for name, price in new.items():
            was = old.get(name)
            if was is not None and price is not None and abs(price - was) > 1e-9:  # noqa: PLR2004
                found.append({
                    "date": after["from"], "what": name,
                    "before": was, "after": price, "change": round(price - was, 6),
                })
    return found[::-1]
