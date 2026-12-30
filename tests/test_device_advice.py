"""What a device is told, worked out from its own runs and the prices of the same days."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from custom_components.utility_tariffs.device_advice import (
    Habit,
    Price,
    Tip,
    advice,
    next_start,
    short_runs,
    tank_cools,
)
from custom_components.utility_tariffs.device_runs import STEP, Run
from custom_components.utility_tariffs.device_types import KINDS

UTC = timezone.utc
FIRST = datetime(2026, 11, 2, tzinfo=UTC)
DAYS = 10
NOW = FIRST + timedelta(days=DAYS)
DUBLIN = ZoneInfo("Europe/Dublin")
HALF = timedelta(minutes=30)


def _night_rate(at: datetime) -> Price:
    return Price(0.12 if at.hour >= 23 or at.hour < 8 else 0.30)


def _prices(price: Any = _night_rate, days: int = DAYS + 1) -> dict[datetime, Price]:
    return {FIRST + HALF * i: price(FIRST + HALF * i) for i in range(days * 48)}


def _run(day: int, clock: str, minutes: int = 60, kwh: float = 2.0, price: float = 0.3) -> Run:
    start = FIRST + timedelta(days=day, hours=int(clock[:2]), minutes=int(clock[3:]))
    return Run(start, start + timedelta(minutes=minutes), kwh, kwh * price)


def _habit(kind: str, runs: list[Run], **more: Any) -> Habit:
    return Habit(KINDS[kind], runs, more.pop("hours", {}), more.pop("rates", {}),
                 more.pop("prices", _prices()), DUBLIN, NOW, **more)


def _daily(night: Any, day: float = 0.0, days: int = DAYS) -> dict[datetime, float]:
    """The kWh of each hour: *night* gives 01:00 to 05:00 by the number of the day."""
    return {
        FIRST + timedelta(days=n, hours=hour): night(n) if 1 <= hour < 5 else day
        for n in range(days) for hour in range(24)
    }


def test_a_dryer_in_the_evening_is_told_the_last_cheap_hour_people_are_up() -> None:
    [tip] = advice(_habit("dryer", [_run(1, "19:00"), _run(3, "20:00"), _run(5, "07:00", price=0.12)]))

    assert tip.kind == "other_time"
    assert tip.saving == pytest.approx(2 * 2.0 * (0.3 - 0.12))
    assert (tip.detail["at"], tip.detail["count"], tip.detail["of"]) == (7 * 60, 2, 3)
    assert tip.detail["paid"] == pytest.approx(1.2)
    assert not tip.detail["solar"]


def test_a_dryer_is_never_told_a_time_people_sleep() -> None:
    """At night alone the rate is cheap, and people are up from 08:00."""
    late = _habit("dryer", [_run(1, "19:00"), _run(2, "19:00")], awake=(8 * 60, 23 * 60))

    assert advice(late) == []


@pytest.mark.parametrize("awake", [(0, 0), (18 * 60, 2 * 60)])
def test_hours_someone_chose_are_followed(awake: tuple[int, int]) -> None:
    [tip] = advice(_habit("dryer", [_run(1, "19:00"), _run(2, "19:00")], awake=awake))

    assert tip.detail["at"] == 23 * 60


def test_a_car_waits_as_short_as_it_can_and_never_starts_before_it_is_plugged_in() -> None:
    [tip] = advice(_habit("charger", [_run(1, "18:00", 120, 14.0), _run(2, "23:30", price=0.12)]))

    assert (tip.kind, tip.detail["at"], tip.detail["after"]) == ("other_time", 23 * 60, True)
    assert tip.saving == pytest.approx(14 * 0.18)


def test_a_car_plugged_in_after_the_cheap_hours_is_told_nothing_it_could_not_do() -> None:
    assert advice(_habit("charger", [_run(1, "08:00", 120)] * 2)) == []


def test_what_the_home_was_selling_costs_the_export_it_loses() -> None:
    def sunny(at: datetime) -> Price:
        noon = 11 <= at.hour < 14
        return Price(0.3, 0.1, 5.0 if noon else 0.0)

    [tip] = advice(_habit("washer", [_run(1, "19:00"), _run(2, "19:00")], prices=_prices(sunny)))

    assert tip.saving == pytest.approx(2 * 2.0 * (0.3 - 0.1))
    assert tip.detail["solar"]
    assert 11 * 60 <= tip.detail["at"] <= 13 * 60


def test_prices_that_move_each_day_are_followed_by_the_day() -> None:
    def moving(at: datetime) -> Price:
        return Price(0.05 if at.hour == 8 + at.day else 0.3)

    habit = _habit("dish", [_run(n, "20:00") for n in (1, 3, 5)], prices=_prices(moving))
    [tip] = advice(habit)

    assert tip.kind == "cheapest_hours"
    assert tip.saving == pytest.approx(3 * 2.0 * 0.25)
    ahead = {at: price for at, price in _prices(moving, DAYS + 2).items() if at >= NOW}
    assert next_start(habit, ahead) == NOW.replace(hour=20)  # the 12th: 8 + 12


def test_there_is_no_next_start_without_a_run_or_prices() -> None:
    assert next_start(_habit("dish", []), _prices()) is None
    assert next_start(_habit("dish", [_run(1, "20:00")]), {}) is None


@pytest.mark.parametrize(("kind", "prices"), [
    ("washer", _prices(lambda _at: Price(0.3))),  # one rate and nothing sold
    ("cook", _prices()),  # dinner is when dinner is
    ("washer", {}),  # no price held
])
def test_no_time_is_advised_where_none_is_cheaper(
    kind: str, prices: dict[datetime, Price]
) -> None:
    assert advice(_habit(kind, [_run(n, "19:00") for n in range(4)], prices=prices)) == []


def test_a_device_that_already_runs_at_the_cheap_rate_is_left_alone() -> None:
    [tip] = advice(_habit("dish", [_run(n, "07:00", price=0.12) for n in range(4)]))

    assert tip == Tip("cheap_already")
    assert tip.as_dict() == {"kind": "cheap_already", "saving": None}


def test_nights_a_desk_was_left_on() -> None:
    hours = _daily(lambda n: 0.09 if n in (2, 5, 6) else 0.001, day=0.05)
    rates = dict.fromkeys(hours, 0.25)

    [tip] = advice(_habit("desk", [], hours=hours, rates=rates))

    assert (tip.kind, tip.detail) == ("left_on", {"count": 3, "of": 10})
    assert tip.saving == pytest.approx(3 * 4 * 0.089 * 0.25, abs=0.005)


def test_standby_that_costs_something_is_told_and_a_watt_is_not() -> None:
    def left(kwh: float) -> list[Tip]:
        hours = _daily(lambda _n: kwh, day=kwh)
        return advice(_habit("tv", [], hours=hours, rates={FIRST: 0.3}))

    tips = [left(0.02), left(0.0005)]

    assert [[tip.kind for tip in found] for found in tips] == [["standby"], []]
    assert tips[0][0].detail == {"watts": 20}
    assert tips[0][0].saving == pytest.approx(0.02 * 24 * 10 * 0.3)


def test_a_fridge_that_takes_more_than_it_did() -> None:
    def held(lately: float) -> Habit:
        first = NOW - timedelta(days=35)
        hours = {
            first + timedelta(hours=n): (lately if n >= 28 * 24 else 1.0) / 24
            for n in range(35 * 24)
        }
        return _habit("fridge", [], hours=hours, rates={FIRST: 0.3})

    [more], [steady] = advice(held(1.5)), advice(held(1.05))

    assert (more.kind, more.detail) == ("uses_more", {"percent": 50, "kwh": 1.5})
    assert more.saving == pytest.approx(0.5 * 10 * 0.3)
    assert steady == Tip("steady")
    assert advice(_habit("fridge", [], hours=_daily(lambda _n: 0.04, 0.04, days=8))) == []


def test_heating_through_the_dear_rate_is_told_when_it_starts() -> None:
    [tip] = advice(_habit("heat", [], hours=_daily(lambda _n: 1.0, day=0.5)))

    assert tip == Tip("before_dear", None, {"at": 8 * 60})
    assert advice(_habit("heat", [], hours=_daily(lambda _n: 1.0))) == []  # only at night
    flat = _prices(lambda _at: Price(0.3))
    assert advice(_habit("heat", [], hours=_daily(lambda _n: 1.0, 1.0), prices=flat)) == []


def _steps(pattern: list[float]) -> dict[datetime, float]:
    count = 2 * 288
    return {NOW - STEP * (count - i): pattern[i % len(pattern)] for i in range(count)}


@pytest.mark.parametrize(("pattern", "found"), [
    ([0.08, 0.08, 0.001, 0.001, 0.001, 0.001], True),  # ten minutes on, twenty off
    ([0.08] * 30 + [0.001] * 30, False),  # two and a half hours on
    ([0.1, 0.1, 0.0, 0.0, 0.0, 0.0], False),  # a meter that counts in tenths
    ([0.0], False),
])
def test_heating_that_starts_and_stops_all_day(pattern: list[float], found: bool) -> None:
    tip = short_runs(_steps(pattern), NOW)

    assert (tip is not None) is found
    if tip:
        assert tip.detail == {"starts": 48, "minutes": 10}


def test_a_tank_that_cools_fast_at_night() -> None:
    def level(an_hour: float) -> list[tuple[datetime, float]]:
        return [(FIRST + STEP * i, 60 - an_hour * ((i % 288) / 12)) for i in range(5 * 288)]

    assert tank_cools(level(2.0), [], DUBLIN) == Tip("tank_cools", None, {"degrees": 2.0})
    assert tank_cools(level(0.5), [], DUBLIN) is None
    heated = [(FIRST + timedelta(days=n), FIRST + timedelta(days=n, hours=4)) for n in range(5)]
    assert tank_cools(level(2.0), heated, DUBLIN) is None  # it was heating
