"""What water, gas and oil went on, worked out from made-up readings."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

import pytest

from custom_components.utility_tariffs.use_advice import (
    Slot,
    against_weather,
    cheaper_heat,
    draws,
    falls_unburned,
    joined,
    lower_flow,
    never_stops,
    outlook,
    shared,
)

UTC = timezone.utc
START = datetime(2026, 11, 1, tzinfo=UTC)
HALF, HOUR, DAY = timedelta(minutes=30), timedelta(hours=1), timedelta(days=1)


def _slots(used: list[float], price: float = 0.1) -> list[Slot]:
    return [Slot(START + HALF * i, one, price) for i, one in enumerate(used)]


# ---- Heating and hot water ----


def test_the_meter_is_shared_by_what_the_boiler_was_doing() -> None:
    burning = {
        "heating": [(START, START + 2 * HOUR)],
        "hot_water": [(START + 3 * HOUR, START + 4 * HOUR)],
    }

    parts = shared(_slots([4, 4, 4, 4, 0, 0, 2, 2, 0, 0, 1, 0]), burning)

    assert {name: round(part.used, 6) for name, part in parts.items()} == {
        "heating": 16, "hot_water": 4, "rest": 1,
    }
    assert sum(part.cost for part in parts.values()) == pytest.approx(2.1)


def test_a_meter_that_counts_late_is_still_given_to_the_boiler() -> None:
    parts = shared(_slots([0, 11]), {"heating": [(START, START + HALF)]})

    assert (parts["heating"].used, parts["rest"].used) == (11, 0)


def test_a_half_hour_of_both_is_split_by_time() -> None:
    burning = {
        "heating": [(START, START + timedelta(minutes=20))],
        "hot_water": [(START + timedelta(minutes=20), START + HALF)],
    }

    parts = shared(_slots([3]), burning)

    assert parts["heating"].used == pytest.approx(2)
    assert parts["hot_water"].used == pytest.approx(1)


@pytest.mark.parametrize(("flow", "tank", "to"), [
    (75, True, 65), (75, None, 65), (75, False, 60), (66, None, None), (64, False, 60),
    (61, False, None), (None, True, None), (400, True, None),
])
def test_a_tank_keeps_the_water_hot_enough_to_be_safe(
    flow: float | None, tank: bool | None, to: int | None
) -> None:
    tip = lower_flow(flow, tank=tank)

    assert (None if tip is None else tip.detail["to"]) == to


@pytest.mark.parametrize(("fuel", "electric", "kind"), [
    (0.10, 0.08, "electric_cheaper"), (0.10, 0.30, "boiler_cheaper"),
    (0.10, 0.1176, None), (None, 0.1, None), (0.1, None, None),
])
def test_the_cheaper_way_to_heat_water_is_named(
    fuel: float | None, electric: float | None, kind: str | None
) -> None:
    tip = cheaper_heat(fuel, electric)

    assert (tip and tip.kind) == kind


# ---- The weather ----


def _weather(late: float, days: int = 50, step: float = 1.0) -> tuple[dict[date, float], dict[date, float]]:
    """Each day takes 5 and 2 for each degree under 15.5. The last two weeks take *late* times it."""
    outside = {date(2026, 10, 1) + DAY * i: 2 + step * (i % 9) for i in range(days)}
    used = {day: 5 + 2 * (15.5 - warm) for day, warm in outside.items()}
    for day in sorted(used)[-14:]:
        used[day] *= late
    return used, outside


@pytest.mark.parametrize(("late", "kind"), [
    (1.2, "more_for_weather"), (0.8, "less_for_weather"), (1.05, None),
])
def test_the_last_weeks_are_judged_by_how_cold_they_were(late: float, kind: str | None) -> None:
    tip = against_weather(*_weather(late))

    assert (tip and tip.kind) == kind
    if tip:
        assert tip.detail == {"percent": 20, "days": 14}


def test_too_little_weather_says_nothing() -> None:
    used, outside = _weather(1.5, days=30)
    assert against_weather(used, outside) is None  # 16 days before are too few
    assert against_weather({}, outside) is None
    assert against_weather(*_weather(1.5, step=0.0)) is None  # every day was as cold
    used, outside = _weather(1.5)
    assert against_weather(used, {day: 20.0 + warm for day, warm in outside.items()}) is None
    assert against_weather({day: -one for day, one in used.items()}, outside) is None


# ---- Water ----


def test_water_that_never_stops_at_night_is_told() -> None:
    nights = [0.006] * 48 * 4

    tip = never_stops(_slots(nights, 3.0), UTC, 1000)

    assert tip is not None
    assert tip.detail == {"litres": 12.0, "nights": 4, "month": 25.92}


@pytest.mark.parametrize("quiet", [48 * 3 + 4, 48 * 1 + 4])
def test_one_dry_hour_of_a_night_ends_the_run(quiet: int) -> None:
    used = [0.006] * 48 * 4
    used[quiet:quiet + 2] = [0, 0]

    assert never_stops(_slots(used), UTC, 1000) is None


def test_each_time_water_was_drawn_is_counted_once() -> None:
    steps = {START + timedelta(minutes=5) * i: 0.0 for i in range(288)}
    for index, litres in ((10, 30.0), (11, 20.0), (13, 5.0), (100, 40.0), (200, 1.0)):
        steps[START + timedelta(minutes=5) * index] = litres

    assert draws(steps) == [55.0, 40.0]
    assert draws({}) == []


def test_a_device_that_runs_all_day_has_no_times() -> None:
    steps = {START + timedelta(minutes=5) * i: 6.0 if i % 4 == 0 else 0.0 for i in range(288)}

    assert draws(steps) == []


# ---- A tank ----


def _tank(*days: float) -> list[tuple[datetime, float]]:
    return [(START + DAY * i + HOUR * h, held) for i, held in enumerate(days) for h in (6, 18)]


def test_the_tank_lasts_as_long_as_the_days_it_was_not_filled_say() -> None:
    held = _tank(300, 290, 280, 900, 890, 880, 870, 860)

    ahead = outlook(held, START + 8 * DAY, UTC)

    assert ahead is not None
    assert (ahead.a_day, ahead.days, ahead.order_in) == (10, 86, 72)


def test_a_tank_read_for_too_few_days_or_standing_still_has_no_end() -> None:
    assert outlook(_tank(300, 290, 280), START + 3 * DAY, UTC) is None
    assert outlook(_tank(*[300] * 9), START + 9 * DAY, UTC) is None
    assert outlook([], START, UTC) is None


def _level(fall: float) -> list[tuple[datetime, float]]:
    """A tank over two days, falling by *fall* an hour while the burner is off."""
    return [(START + HOUR * h, 1000 - fall * h) for h in range(48)]


def test_a_tank_that_falls_with_the_burner_off_is_told() -> None:
    burning = [(START + 12 * HOUR, START + 13 * HOUR), (START + 30 * HOUR, START + 31 * HOUR)]

    tip = falls_unburned(_level(3), burning, START)

    assert tip is not None
    assert (tip.kind, tip.detail["count"]) == ("tank_falls", 3)
    assert falls_unburned(_level(0.2), burning, START) is None
    assert falls_unburned(_level(3), [(START, START + 40 * HOUR)], START) is None
    assert falls_unburned([], burning, START) is None


def test_times_that_touch_are_one() -> None:
    first, second = (START, START + 2 * HOUR), (START + HOUR, START + 3 * HOUR)

    assert joined([second], [first, (START + 5 * HOUR, START + 6 * HOUR)]) == [
        (START, START + 3 * HOUR), (START + 5 * HOUR, START + 6 * HOUR),
    ]
