"""What water, gas, oil and other heating fuel went on, and what could make it less.

A gas or oil meter counts the whole home. What it counted is shared between heating and hot water by
when the boiler said it was doing each. What a tank held gives how fast it empties. A saving is
given only where the home's own readings show it, so a lower flow temperature has none.

Pure Python: no Home Assistant import.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta, tzinfo
from itertools import pairwise
from statistics import fmean, median, pstdev

from .device_advice import Tip

type Spans = Sequence[tuple[datetime, datetime]]
type Levels = Sequence[tuple[datetime, float]]

HALF_HOUR = timedelta(minutes=30)
_HOUR = timedelta(hours=1)
_DAY = timedelta(days=1)

HEATING, HOT_WATER, REST = "heating", "hot_water", "rest"


@dataclass(frozen=True)
class Slot:
    """What a meter counted in one half hour, in the tariff's unit, and what it cost."""

    start: datetime
    used: float
    price: float


@dataclass(frozen=True)
class Part:
    """What one use took and cost."""

    used: float = 0.0
    cost: float = 0.0

    def plus(self, used: float, price: float) -> Part:
        return Part(self.used + used, self.cost + used * price)


# ---- Heating and hot water ----


def _overlap(spans: Spans, start: datetime, end: datetime) -> float:
    return sum(
        max((min(end, until) - max(start, since)).total_seconds(), 0.0) for since, until in spans
    )


def _ran(burning: Mapping[str, Spans], start: datetime) -> dict[str, float]:
    """The seconds of a half hour each one was on. Empty when none was."""
    ran = {name: _overlap(spans, start, start + HALF_HOUR) for name, spans in burning.items()}
    return ran if any(ran.values()) else {}


def shared(slots: Iterable[Slot], burning: Mapping[str, Spans]) -> dict[str, Part]:
    """What the meter counted, given to what the boiler was doing at the time.

    A meter that counts in big steps moves after the gas has burned, so when the boiler was at rest
    the half hour before is looked at. What was used after a longer rest is the rest: a hob, a fire.
    """
    found = {name: Part() for name in (*burning, REST)}
    for slot in slots:
        ran = _ran(burning, slot.start) or _ran(burning, slot.start - HALF_HOUR)
        whole = sum(ran.values())
        if not whole:
            found[REST] = found[REST].plus(slot.used, slot.price)
            continue
        for name, seconds in ran.items():
            found[name] = found[name].plus(slot.used * seconds / whole, slot.price)
    return found


# The lowest flow temperature suggested. A boiler that fills a hot water tank has to be hotter,
# to keep bacteria from growing in the tank.
_FLOW_WITH_TANK, _FLOW = 65, 60
_FLOW_WORTH = 3.0
_FLOW_MOST = 95.0  # a reading above it is not of water in a boiler


def lower_flow(flow: float | None, *, tank: bool | None) -> Tip | None:
    """That the boiler heats its water hotter than it needs to, in degrees Celsius.

    Until someone says there is no tank, there is taken to be one.
    """
    least = _FLOW if tank is False else _FLOW_WITH_TANK
    if flow is None or not least + _FLOW_WORTH <= flow <= _FLOW_MOST:
        return None
    return Tip("lower_flow", None, {"flow": round(flow), "to": least, "tank": tank is not False})


_BOILER = 0.85  # of the fuel's heat that reaches the water, in a condensing boiler heating a tank
_WORTH = 0.95


def cheaper_heat(fuel_kwh: float | None, electric_kwh: float | None) -> Tip | None:
    """Which heats a tank for less: the boiler, or an immersion heater in the cheapest hours."""
    if fuel_kwh is None or electric_kwh is None:
        return None
    boiler = fuel_kwh / _BOILER
    detail = {"boiler": round(boiler, 4), "electric": round(electric_kwh, 4),
              "efficiency": round(_BOILER * 100)}
    if electric_kwh < boiler * _WORTH:
        return Tip("electric_cheaper", None, detail)
    return Tip("boiler_cheaper", None, detail) if boiler < electric_kwh * _WORTH else None


# ---- The weather ----

_BASE = 15.5  # a home needs no heating on a day warmer than this, on average, in degrees Celsius
_LATELY = 14
_LEAST_BEFORE = 21
_LEAST_SPREAD = 1.5
_COLD = 3.0  # degree days a day, so the last days say something of the heating
_CHANGED = 0.12


def against_weather(used: Mapping[date, float], outside: Mapping[date, float]) -> Tip | None:
    """How the last two weeks compare with what the weeks before say such weather takes.

    A line is drawn through the days before, from how cold each was and what it took, so hot water
    and cooking are not taken for heating.
    """
    days = sorted(day for day in used if day in outside)
    if not days:
        return None
    since = days[-1] - timedelta(days=_LATELY - 1)
    cold = {day: max(_BASE - outside[day], 0.0) for day in days}
    before, lately = [d for d in days if d < since], [d for d in days if d >= since]
    if len(before) < _LEAST_BEFORE or len(lately) < _LATELY - 2:
        return None
    if pstdev(cold[d] for d in before) < _LEAST_SPREAD or fmean(cold[d] for d in lately) < _COLD:
        return None
    line = _line([(cold[day], used[day]) for day in before])
    expected = sum(line[0] + line[1] * cold[day] for day in lately)
    if line[1] <= 0 or expected <= 0:
        return None
    change = sum(used[day] for day in lately) / expected - 1
    if abs(change) < _CHANGED:
        return None
    kind = "more_for_weather" if change > 0 else "less_for_weather"
    return Tip(kind, None, {"percent": round(abs(change) * 100), "days": len(lately)})


def _line(points: Sequence[tuple[float, float]]) -> tuple[float, float]:
    """The straight line closest to the points: where it starts and how it climbs."""
    across, up = fmean(x for x, _ in points), fmean(y for _, y in points)
    climb = sum((x - across) * (y - up) for x, y in points)
    slope = climb / sum((x - across) ** 2 for x, _ in points)
    return up - slope * across, slope


# ---- Water ----

_NIGHT = range(1, 5)  # the hours from 01:00 to 05:00
_NIGHTS = 3
_MONTH_HOURS = 24 * 30


def never_stops(slots: Iterable[Slot], zone: tzinfo, litres: float) -> Tip | None:
    """That water ran in every hour of each of the last nights: a leak, or a toilet that refills.

    *litres* is how many there are in the tariff's unit. The smallest night is what always runs.
    """
    nights: dict[date, dict[int, float]] = {}
    price = 0.0
    for slot in slots:
        local, price = slot.start.astimezone(zone), slot.price
        if local.hour in _NIGHT:
            hours = nights.setdefault(local.date(), {})
            hours[local.hour] = hours.get(local.hour, 0.0) + slot.used
    ran: list[float] = []
    last = max((day for day, hours in nights.items() if len(hours) == len(_NIGHT)), default=None)
    while last is not None and len(hours := nights.get(last, {})) == len(_NIGHT):
        if min(hours.values()) <= 0:
            break
        ran.append(sum(hours.values()) / len(_NIGHT))
        last -= _DAY
    if len(ran) < _NIGHTS:
        return None
    each = min(ran)
    return Tip("never_stops", None, {
        "litres": round(each * litres, 1), "nights": len(ran),
        "month": round(each * price * _MONTH_HOURS, 2),
    })


_PAUSE = timedelta(minutes=5)
_LEAST_DRAW = 3.0  # litres. Less is a tap that dripped, or a tick of the meter
_MOST_A_DAY = 20


def draws(steps: Mapping[datetime, float]) -> list[float]:
    """The litres of each time water was drawn, from what a meter counted in each five minutes.

    None are given for one that runs so often that the times say nothing, such as a toilet's.
    """
    ran = sorted(at for at, litres in steps.items() if litres > 0)
    found: list[float] = []
    for index, at in enumerate(ran):
        if index and at - ran[index - 1] <= 2 * _PAUSE:
            found[-1] += steps[at]
        else:
            found.append(steps[at])
    found = [litres for litres in found if litres >= _LEAST_DRAW]
    days = max((max(steps) - min(steps)) / _DAY, 1.0) if steps else 1.0
    return found if len(found) <= _MOST_A_DAY * days else []


# ---- A tank ----

_FILL = 0.04  # of what the tank held: a smaller rise is the sensor, or the warmth of the day
_TANK_DAYS = 14
_LEAST_DAYS = 5
_DELIVERY = 14  # days left in the tank when the next fill should be ordered


@dataclass(frozen=True)
class Outlook:
    """How long a tank will last at the pace of the last days."""

    a_day: float
    days: int
    order_in: int  # days


def outlook(levels: Levels, now: datetime, zone: tzinfo) -> Outlook | None:
    """How fast the tank empties, leaving out the days it was filled. None with too few days."""
    by_day: dict[date, list[float]] = {}
    for at, level in levels:
        if at >= now - timedelta(days=_TANK_DAYS):
            by_day.setdefault(at.astimezone(zone).date(), []).append(level)
    held = [(day, median(found)) for day, found in sorted(by_day.items())]
    used, days = 0.0, 0
    for (before, high), (after, low) in pairwise(held):
        if low - high <= max(high, low) * _FILL:
            used, days = used + high - low, days + (after - before).days
    if days < _LEAST_DAYS or used <= 0:
        return None
    left = held[-1][1] / (used / days)
    return Outlook(used / days, round(left), max(round(left) - _DELIVERY, 0))


_STILL = 4 * _HOUR
_SETTLE = _HOUR  # oil in the pipes and the sensor settle after the burner stops
_LEAST_FALL = 0.01
_FALLS = 2


def falls_unburned(levels: Levels, burning: Spans, since: datetime) -> Tip | None:
    """That the tank fell while the burner was off, more than once: a leak, or a theft."""
    if not levels:
        return None
    ends = [since, *(until for _, until in burning)]
    starts = [*(start for start, _ in burning), levels[-1][0] + _HOUR]
    falls = []
    for off, on in zip(ends, starts, strict=True):
        still = [level for at, level in levels if off + _SETTLE <= at and at + _HOUR <= on]
        if on - off < _STILL + _SETTLE or len(still) < _STILL / _HOUR:
            continue
        fall = fmean(still[:2]) - fmean(still[-2:])
        if fall >= max(still) * _LEAST_FALL:
            falls.append(fall)
    if len(falls) < _FALLS:
        return None
    return Tip("tank_falls", None, {"amount": round(sum(falls), 1), "count": len(falls)})


def joined(*several: Spans) -> list[tuple[datetime, datetime]]:
    """The stretches in which any of them was on, one after another."""
    found: list[tuple[datetime, datetime]] = []
    for start, end in sorted(span for spans in several for span in spans):
        if found and start <= found[-1][1]:
            found[-1] = (found[-1][0], max(found[-1][1], end))
        else:
            found.append((start, end))
    return found
