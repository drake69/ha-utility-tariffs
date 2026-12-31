"""What each device did in the last days, and what it could do to cost less.

This gathers what `device_advice` works from: the runs, the hours and the prices of the same days.
The advice for every device is worked out together and kept for half an hour, as the runs of one
device say little that is new within it. `more_of` is what the card shows when a device is opened.
"""

from __future__ import annotations

import asyncio
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta, timezone, tzinfo
from typing import TYPE_CHECKING, Any

from homeassistant.const import UnitOfTemperature
from homeassistant.util import dt as dt_util
from utility_tariffs_lib.tariff.defaults import SLOT_SECONDS
from utility_tariffs_lib.tariff.slots import local_midnight

from .board import home_of
from .device_advice import (
    HALF_HOUR,
    Habit,
    Price,
    Tip,
    advice,
    next_start,
    short_runs,
    tank_cools,
)
from .device_book import RUN_DAYS, Traces, levels_of, past_hours, traces_of
from .device_cars import ends_of, who
from .device_costs import Hours
from .device_looks import Look, Looks
from .device_peak import together_at_peak
from .device_prefs import Device, DeviceList
from .device_prices import DayPricer
from .device_runs import Run, spans_of
from .device_types import DRYER, KINDS, WARM, WATER
from .device_weather import drying_time
from .past_bills import Home
from .windows import end_of_tomorrow

if TYPE_CHECKING:
    from .coordinator import TariffCoordinator

_KEPT = timedelta(minutes=30)
_HISTORY = timedelta(days=36)  # a week to compare with the four before it
MAX_RUNS = 5
_FAHRENHEIT = 1.8


@dataclass
class DeviceDiary:
    """The advice of one tariff's devices, kept between requests."""

    _read: datetime | None = None
    _for: tuple[Any, ...] = ()
    tips: dict[str, list[Tip]] = field(default_factory=dict)

    async def advice(
        self, coordinator: TariffCoordinator, shown: Mapping[str, Look], devices: Sequence[Device]
    ) -> dict[str, list[Tip]]:
        """What to say about each device shown, by its sensor."""
        now, asked = dt_util.utcnow(), (tuple(devices), dict(shown))
        async with coordinator.held("diary_lock", asyncio.Lock):
            if self._read is None or now - self._read >= _KEPT or asked != self._for:
                self.tips = await _advice(coordinator, shown, devices)
                self._read, self._for = now, asked
        return self.tips


async def shown_with(
    coordinator: TariffCoordinator, devices: Sequence[Device]
) -> dict[str, Look]:
    """What is shown with each device that has a cost of its own."""
    looks = Looks(coordinator.hass, await DeviceList(coordinator.hass).looks())
    return {device.id: looks.of(device.id, device.name) for device in devices if not device.hidden}


async def _advice(
    coordinator: TariffCoordinator, shown: Mapping[str, Look], devices: Sequence[Device]
) -> dict[str, list[Tip]]:
    home = home_of(coordinator)
    if home is None or not home.history.between(date.min, date.max):
        return {}
    async with coordinator.held("device_lock", asyncio.Lock):
        traces = await traces_of(coordinator, home, devices)
        hours, rates = await past_hours(coordinator, home, devices, traces.now - _HISTORY)
    run, zone = coordinator.hass.async_add_executor_job, coordinator.data.definition.timezone
    prices = await run(past_prices, home, traces.now)
    ahead = prices_ahead(coordinator, traces.now)
    warm = await _temperatures(coordinator, shown, traces.now)
    found = {}
    for device, look in shown.items():
        habit = Habit(
            KINDS[look.kind], traces.runs(device), hours.get(device, {}), rates,
            {**ahead, **prices}, zone, traces.now, _minutes(look.awake),
        )
        tips = await run(advice, habit)
        seen = _seen(look, traces.steps.get(device, {}), warm, habit)
        found[device] = [*_with_next(tips, habit, ahead), *seen]
        if look.kind == DRYER:
            found[device] += await _outside(coordinator, habit)
    for device, tip in together_at_peak(coordinator, hours).items():
        found[device].append(tip)
    # "Nothing to change" beside something to change would read as a mistake.
    return {device: _without_fine(tips) for device, tips in found.items()}


def _without_fine(tips: list[Tip]) -> list[Tip]:
    if len(tips) < 2:  # noqa: PLR2004
        return tips
    return [tip for tip in tips if tip.kind not in ("steady", "cheap_already")]


def _minutes(awake: tuple[str, str]) -> tuple[int, int]:
    up, down = (int(clock[:2]) * 60 + int(clock[3:5]) for clock in awake)
    return up, down


def past_prices(home: Home, now: datetime) -> dict[datetime, Price]:
    """What each recorded half hour of the last days cost to buy, what selling paid and how much
    the home sold in it."""
    today = now.astimezone(home.data.definition.timezone).date()
    pricer, found = DayPricer(home.history, home.data, home.options, today), {}
    for held in home.history.between(today - timedelta(days=RUN_DAYS), today):
        day = held.by_slots_of(SLOT_SECONDS)
        begin = day.start.astimezone(timezone.utc)
        rows = zip(pricer.prices(day).paid, pricer.sold(day), day.flows["export"], strict=True)
        for index, (paid, sold, spare) in enumerate(rows):
            if paid is not None:
                found[begin + HALF_HOUR * index] = Price(paid, sold, spare)
    return found


def prices_ahead(coordinator: TariffCoordinator, now: datetime) -> dict[datetime, Price]:
    """The prices held from the start of today to the end of tomorrow, with nothing to sell."""
    data, found = coordinator.data, {}
    last = end_of_tomorrow(data, now)
    at = local_midnight(now.astimezone(data.definition.timezone).date(), data.definition.timezone)
    at = at.astimezone(timezone.utc)
    for slot in data.slots:
        while at < min(slot.end, last):
            if at >= slot.start:
                found[at] = Price(float(slot.import_price))
            at += HALF_HOUR
    return found


def _with_next(tips: Sequence[Tip], habit: Habit, ahead: Mapping[datetime, Price]) -> list[Tip]:
    """Say when the next cheap start is, where the cheapest hours move from day to day."""
    found = []
    for tip in tips:
        if tip.kind == "cheapest_hours" and (start := next_start(habit, ahead)) is not None:
            tip = replace(tip, detail={**tip.detail, "next": start.isoformat()})  # noqa: PLW2901
        found.append(tip)
    return found


def _seen(
    look: Look, steps: Hours, warm: Mapping[str, list[tuple[datetime, float]]], habit: Habit
) -> list[Tip]:
    """What the five-minute readings and a thermometer show."""
    found = []
    if habit.kind.comfort:
        found.append(short_runs(steps, habit.now))
    if look.kind == WATER and (level := warm.get(look.shows.get(WARM, ""))):
        found.append(tank_cools(level, spans_of(steps, habit.now), habit.zone))
    return [tip for tip in found if tip is not None]


async def _temperatures(
    coordinator: TariffCoordinator, shown: Mapping[str, Look], now: datetime
) -> dict[str, list[tuple[datetime, float]]]:
    """The temperature of each hot water tank over the last days, in degrees Celsius."""
    sensors = [look.shows[WARM] for look in shown.values()
               if look.kind == WATER and look.shows.get(WARM, "").startswith("sensor.")]
    read = await levels_of(coordinator, sensors, (now - timedelta(days=RUN_DAYS), now), "5minute")
    return {
        sensor: [(at, (value - 32) / _FAHRENHEIT if _fahrenheit(coordinator, sensor) else value)
                 for at, value in level]
        for sensor, level in read.items()
    }


def _fahrenheit(coordinator: TariffCoordinator, sensor: str) -> bool:
    state = coordinator.hass.states.get(sensor)
    unit = None if state is None else state.attributes.get("unit_of_measurement")
    return bool(unit == UnitOfTemperature.FAHRENHEIT)


async def _outside(coordinator: TariffCoordinator, habit: Habit) -> list[Tip]:
    """That tomorrow is a day to dry washing on the line, and what a load in the dryer costs."""
    if not habit.runs or (dry := await drying_time(coordinator.hass, habit.zone)) is None:
        return []
    each = sum(run.cost for run in habit.runs) / len(habit.runs)
    return [Tip("dry_outside", None, {
        "from": dry[0].isoformat(), "to": dry[1].isoformat(), "each": round(each, 2),
    })]


# ---- One device, opened ----


async def more_of(
    coordinator: TariffCoordinator, devices: Sequence[Device], device: str
) -> dict[str, Any]:
    """The last runs of a device, the latest first, its temperature today and its advice."""
    home, shown = home_of(coordinator), await shown_with(coordinator, devices)
    if home is None or device not in shown:
        return {"runs": [], "warm": None, "tips": []}
    look = shown[device]
    async with coordinator.held("device_lock", asyncio.Lock):
        traces = await traces_of(coordinator, home, devices)
    tips = await coordinator.held("diary", DeviceDiary).advice(coordinator, shown, devices)
    warm = look.shows.get(WARM, "")
    cars = {car.id: car.name for car in look.cars}
    sensors = [*cars, *([warm] if warm.startswith("sensor.") else [])]
    since = traces.now - timedelta(days=RUN_DAYS)
    levels = await levels_of(coordinator, sensors, (since, traces.now), "5minute")
    runs = traces.runs(device)[-MAX_RUNS:]
    zone = coordinator.data.definition.timezone
    return {
        "runs": [_run(run, cars, levels, warm) for run in reversed(runs)],
        "warm": _today(levels.get(warm, []), traces, device, zone),
        "tips": [tip.as_dict() for tip in tips.get(device, [])],
    }


def _run(
    run: Run, cars: Mapping[str, str], levels: Mapping[str, list[tuple[datetime, float]]],
    warm: str,
) -> dict[str, Any]:
    found: dict[str, Any] = {
        "start": run.start.isoformat(), "end": run.end.isoformat(),
        "kwh": round(run.kwh, 3), "cost": round(run.cost, 2),
    }
    hour = timedelta(hours=1)
    car = who({name: levels.get(name, []) for name in cars}, run.start - hour, run.end + hour)
    if cars:
        found["car"] = None if car is None else cars[car]
    ends = ends_of(levels.get(car or warm, []), run.start, run.end)
    if ends is not None and ends[1] > ends[0]:
        found["from"], found["to"] = round(ends[0]), round(ends[1])
    return found


def _today(
    level: Sequence[tuple[datetime, float]], traces: Traces, device: str, zone: tzinfo
) -> dict[str, Any] | None:
    """Today's temperature and when the device was running, for a chart."""
    begin = local_midnight(traces.now.astimezone(zone).date(), zone)
    today = [(at, value) for at, value in level if at >= begin]
    if len(today) < 2:  # noqa: PLR2004
        return None
    steps = {at: kwh for at, kwh in traces.steps.get(device, {}).items() if at >= begin}
    return {
        "start": begin.isoformat(),
        "read": [[at.isoformat(), round(value, 1)] for at, value in today],
        "ran": [[start.isoformat(), end.isoformat()]
                for start, end in spans_of(steps, traces.now, finished=False)],
    }


async def ways_of(
    coordinator: TariffCoordinator, devices: Sequence[Device]
) -> list[dict[str, Any]]:
    """The one biggest saving of each device over the last days, the biggest first."""
    shown = await shown_with(coordinator, devices)
    tips = await coordinator.held("diary", DeviceDiary).advice(coordinator, shown, devices)
    names = {device.id: device.name for device in devices}
    best = {
        device: max(worth, key=lambda tip: tip.saving or 0.0).as_dict()
        for device, found in tips.items() if (worth := [tip for tip in found if tip.saving])
    }
    rows = [{"id": device, "name": names[device], **tip} for device, tip in best.items()]
    return sorted(rows, key=lambda way: -way["saving"])
