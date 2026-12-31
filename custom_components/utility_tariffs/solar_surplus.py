"""What the panels are expected to make beyond what the home uses, and what to do with it.

Each half hour of today and tomorrow has the solar forecast, the energy the home usually uses then,
and what is left. A home battery takes what is left until it is full, and gives it back when the
sun is not enough, so only the energy it has no room for is to spare. The price of a kWh sold and
of a kWh bought then says whether to use it or to sell it.

It is an estimate for planning. No bill, price or plan comparison reads it. No Home Assistant
import.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta, timezone, tzinfo
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from utility_tariffs_lib.tariff import PriceSlot, SlotDay

SLOT = timedelta(minutes=30)
HALF_HOURS = 48
_SLOT_SECONDS = 1800  # the days may be kept by the quarter hour
LEAST_KWH = 0.1  # in a half hour, or 200 W: less than this is not worth moving anything for
LEAST_DAYS = 3  # of recorded use, before anything is said of what the home usually uses
_WHOLE_DAY = 0.9  # the share of a day that must be recorded for it to count
_WEEKEND = 5  # Saturday, as `weekday` counts
_ROUND = 3

type Use = Callable[[datetime], float]  # the kWh usually used in the half hour that starts then


@dataclass(frozen=True)
class HalfHour:
    """One half hour of the forecast, in kWh."""

    start: datetime
    solar: float
    used: float
    spare: float  # solar beyond what the home uses and the battery takes

    @property
    def end(self) -> datetime:
        return self.start + SLOT


@dataclass(frozen=True)
class Battery:
    """What the battery holds now and can hold, in kWh.

    *usual* is what it usually holds as the half hour that starts then begins, or None when that is
    not known. A home that charges at night starts the next day with more than the evening left."""

    held: float = 0.0
    capacity: float = 0.0
    usual: Callable[[datetime], float | None] = lambda _moment: None


@dataclass(frozen=True)
class Stretch:
    """Half hours in a row with energy to spare."""

    start: datetime
    end: datetime
    kwh: float


# ---- The forecast and the usual use, by half hour ----


def by_half_hour(forecasts: Iterable[Mapping[datetime, float]]) -> dict[datetime, float]:
    """The kWh of each half hour, from forecasts that give the Wh from each time on.

    A forecast by the hour is spread over both halves. One that also names the half hours keeps
    them. Times such as sunrise, which some forecasts add, count for the hour they are in."""
    total: dict[datetime, float] = defaultdict(float)
    for forecast in forecasts:
        hours: dict[datetime, list[tuple[datetime, float]]] = defaultdict(list)
        for at, watt_hours in forecast.items():
            moment = at.astimezone(timezone.utc)
            hour = moment.replace(minute=0, second=0, microsecond=0)
            hours[hour].append((moment, max(0.0, watt_hours) / 1000))
        halves = _names_half_hours(hours.values())
        for hour, rows in hours.items():
            for moment, kwh in rows:
                if halves:
                    total[hour + SLOT * (moment.minute // 30)] += kwh
                else:
                    total[hour] += kwh / 2
                    total[hour + SLOT] += kwh / 2
    return dict(total)


def _names_half_hours(hours: Iterable[Sequence[tuple[datetime, float]]]) -> bool:
    """Whether most hours have a figure on the hour and one on the half hour."""
    found = [{moment.minute for moment, _kwh in rows} for rows in hours]
    return sum({0, 30} <= minutes for minutes in found) * 2 > len(found)


def usual_use(days: Sequence[SlotDay], made: Mapping[date, Sequence[float]] | None) -> Use | None:
    """The average use of each half hour of the clock over *days*, weekends apart from weekdays.

    With a meter for the whole home it is that meter's. *made* is what the panels made in each half
    hour, for a home with no such meter: its use is then what was bought and made, less what was
    sold and what went into the battery. None with too few days recorded."""
    halves = [day.by_slots_of(_SLOT_SECONDS) for day in days]
    known = [(day, found) for day in halves if day.coverage >= _WHOLE_DAY
             if (found := _used(day, made)) is not None]
    if len(known) < LEAST_DAYS:
        return None
    sums: dict[tuple[bool, int], list[float]] = defaultdict(list)
    for day, used in known:
        for index, kwh in enumerate(used):
            local = (day.start.astimezone(timezone.utc) + SLOT * index).astimezone(day.tz)
            sums[local.weekday() >= _WEEKEND, _clock(local)].append(kwh)
    means = {key: sum(values) / len(values) for key, values in sums.items()}
    zone = known[0][0].tz

    def use(moment: datetime) -> float:
        local = moment.astimezone(zone)
        weekend, index = local.weekday() >= _WEEKEND, _clock(local)
        return means.get((weekend, index), means.get((not weekend, index), 0.0))

    return use


def usual_charge(days: Sequence[SlotDay], capacity: float) -> Callable[[datetime], float | None]:
    """The average energy in the battery as each half hour of the clock begins, over *days*."""
    seen: dict[int, list[float]] = defaultdict(list)
    for day in days:
        # as each half hour ends
        for index, percent in enumerate(day.by_slots_of(_SLOT_SECONDS).soc_pct):
            if percent is not None:
                end = day.start.astimezone(timezone.utc) + SLOT * (index + 1)
                seen[_clock(end.astimezone(day.tz))].append(percent)
    means = {
        clock: capacity * sum(values) / len(values) / 100
        for clock, values in seen.items() if len(values) >= LEAST_DAYS
    }
    zone = days[0].tz if days else timezone.utc
    return lambda moment: means.get(_clock(moment.astimezone(zone)))


def _clock(local: datetime) -> int:
    return local.hour * 2 + local.minute // 30


def _used(day: SlotDay, made: Mapping[date, Sequence[float]] | None) -> list[float] | None:
    """What the home used in each half hour of *day*, or None when it is not known."""
    if any(day.loads["house"]):
        return list(day.loads["house"])
    solar = (made or {}).get(day.day)
    if solar is None or len(solar) != day.slot_count:
        return None
    flows = day.flows
    return [
        max(0.0, bought + sun + out - sold - into)
        for bought, sun, out, sold, into in zip(
            flows["import"], solar, flows["battery_discharge"], flows["export"],
            flows["battery_charge"], strict=True,
        )
    ]


# ---- What is to spare ----


def ahead(
    solar: Mapping[datetime, float], use: Use, battery: Battery, span: tuple[datetime, datetime]
) -> list[HalfHour]:
    """Each half hour from the one holding the start of *span* to its end, in order.

    The battery starts at what it holds now. When the sun comes up on a later day it holds at least
    what it usually does then, which is how charging it from the grid at night is counted."""
    first, end = (moment.astimezone(timezone.utc) for moment in span)
    start = first.replace(minute=first.minute // 30 * 30, second=0, microsecond=0)
    held, found, dark = battery.held, list[HalfHour](), False
    while start < end:
        made, used = solar.get(start, 0.0), use(start)
        if made > 0 and dark:
            held = max(held, battery.usual(start) or 0.0)
        dark = made <= 0
        left = made - used
        room = battery.capacity - held
        moved = min(left, room) if left > 0 else max(left, -held)
        held += moved
        found.append(HalfHour(start, made, used, max(0.0, left - moved) if left > 0 else 0.0))
        start += SLOT
    return found


def on_day(rows: Sequence[HalfHour], day: date, zone: tzinfo) -> list[HalfHour]:
    return [row for row in rows if row.start.astimezone(zone).date() == day]


def spare(rows: Iterable[HalfHour]) -> float:
    return round(sum(row.spare for row in rows), _ROUND)


def best_stretch(rows: Sequence[HalfHour]) -> Stretch | None:
    """The run of half hours with the most to spare, or None when no half hour has enough."""
    runs: list[Stretch] = []
    for row in rows:
        if row.spare < LEAST_KWH:
            continue
        if runs and runs[-1].end == row.start:
            runs[-1] = replace(runs[-1], end=row.end, kwh=runs[-1].kwh + row.spare)
        else:
            runs.append(Stretch(row.start, row.end, row.spare))
    found = max(runs, key=lambda run: run.kwh, default=None)
    return None if found is None else replace(found, kwh=round(found.kwh, _ROUND))


# ---- What it is worth ----


@dataclass(frozen=True)
class Worth:
    """Whether to use the energy to spare or to sell it, for each kWh."""

    sold: float  # what a kWh to spare earns, on average over them
    bought: float  # the cheapest a kWh can be bought for in the same days
    kwh: float

    @property
    def use_it(self) -> bool:
        return self.bought > self.sold

    @property
    def gain(self) -> float:
        """What a kWh used while it is to spare saves against the cheapest time to buy it."""
        return self.bought - self.sold


def worth_of(rows: Sequence[HalfHour], slots: Sequence[PriceSlot]) -> Worth | None:
    """What the energy to spare in *rows* earns, against the cheapest price of the same time."""
    prices = [(row, slot) for row in rows if (slot := _slot(slots, row.start)) is not None]
    kwh = sum(row.spare for row, _slot_ in prices)
    if not kwh:
        return None
    sold = sum(row.spare * float(slot.export_price) for row, slot in prices) / kwh
    return Worth(sold, min(float(slot.import_price) for _row, slot in prices), kwh)


def _slot(slots: Sequence[PriceSlot], moment: datetime) -> PriceSlot | None:
    return next((slot for slot in slots if slot.start <= moment < slot.end), None)


@dataclass(frozen=True)
class Job:
    """Something to run: how much energy it takes, spread evenly over how long."""

    kwh: float
    length: timedelta


@dataclass(frozen=True)
class Placed:
    """When to run a job, and what it then costs."""

    start: datetime
    end: datetime
    cost: float  # what is bought for it, and what selling the rest of it would have paid
    from_solar: float  # kWh
    cost_now: float  # the same job started in the first half hour

    @property
    def saving(self) -> float:
        return self.cost_now - self.cost


def best_time(
    rows: Sequence[HalfHour], slots: Sequence[PriceSlot], job: Job
) -> Placed | None:
    """The start that costs least, counting the energy to spare at what it would have been sold for.

    The earliest of equal starts. None when the prices or the forecast stop before the job ends."""
    count = -(-job.length // SLOT)
    each = job.kwh / count
    costs = [_costs(row, _slot(slots, row.start), each) for row in rows]
    best: tuple[float, int] | None = None
    first: float | None = None
    for index in range(len(rows) - count + 1):
        run = costs[index:index + count]
        if any(cost is None for cost in run):
            continue
        total = sum(cost for cost in run if cost is not None)
        first = total if index == 0 else first
        if best is None or total < best[0] - 1e-9:
            best = (total, index)
    if best is None:
        return None
    cost, index = best
    held = rows[index:index + count]
    return Placed(
        held[0].start, held[0].start + job.length, cost,
        round(sum(min(each, row.spare) for row in held), _ROUND),
        cost if first is None else first,
    )


def _costs(row: HalfHour, slot: PriceSlot | None, kwh: float) -> float | None:
    if slot is None:
        return None
    own = min(kwh, row.spare)
    return own * float(slot.export_price) + (kwh - own) * float(slot.import_price)
