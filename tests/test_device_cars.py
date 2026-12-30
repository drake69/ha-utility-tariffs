"""Which car a charge went into, told from the battery levels."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from custom_components.utility_tariffs.device_cars import cars_by_hour, ends_of, use_of

START = datetime(2026, 11, 13, tzinfo=timezone.utc)
RATES = {START + timedelta(hours=hour): 0.3 if hour < 8 else 0.1 for hour in range(24)}


def _hours(**kwh: float) -> dict[datetime, float]:
    """`h20=7.0` is what the charger gave from eight in the evening."""
    return {START + timedelta(hours=int(name[1:])): value for name, value in kwh.items()}


def _level(*values: float, first: int = 0) -> list[tuple[datetime, float]]:
    return [(START + timedelta(hours=first + i), value) for i, value in enumerate(values)]


def test_a_charge_goes_to_the_car_that_filled() -> None:
    hours = _hours(h1=7, h2=7, h3=3)
    levels = {"blue": _level(40, 45, 55, 63, 65), "red": _level(80, 80, 80, 80, 80)}

    used = use_of(["blue", "red"], hours, RATES, levels)

    assert (used["blue"].kwh, used["blue"].cost) == (17, pytest.approx(17 * 0.3))
    assert (used["red"].kwh, used["red"].cost) == (0, 0)


def test_two_cars_in_a_row_are_told_apart_by_the_hour() -> None:
    hours = _hours(h1=7, h2=7, h3=7, h4=7)
    levels = {
        "blue": _level(40, 45, 55, 60, 60, 60), "red": _level(30, 30, 30, 36, 46, 51),
    }

    found = {at.hour: car for at, car in cars_by_hour(hours, levels).items()}

    assert found[1] == "blue"
    assert found[4] == "red"


@pytest.mark.parametrize("levels", [
    {},
    {"blue": []},  # nothing read of it
    {"blue": _level(80, 80, 80, 80)},  # another car charged
    {"blue": _level(40, 45, 55, 60), "red": _level(20, 25, 35, 40)},  # two alike
    {"blue": _level(60, 50, 40, 30)},  # it was being driven
])
def test_a_charge_that_fits_no_car_is_nobodys(
    levels: dict[str, list[tuple[datetime, float]]]
) -> None:
    assert cars_by_hour(_hours(h1=7, h2=7), levels) == {}


def test_a_charger_at_rest_charges_nobody() -> None:
    assert cars_by_hour(_hours(h1=0.01), {"blue": _level(40, 45, 55)}) == {}


def test_a_slow_charge_is_seen_over_its_whole_length() -> None:
    hours = _hours(h1=1, h2=1, h3=1, h4=1)

    found = cars_by_hour(hours, {"blue": _level(40, 40, 40.8, 41.4, 42, 42.5)})

    assert set(found.values()) == {"blue"} and len(found) == 4


def test_an_hour_with_no_price_costs_nothing() -> None:
    late = {START + timedelta(days=2): 7.0}
    levels = {"blue": _level(40, 50, 60, first=47)}

    assert use_of(["blue"], late, RATES, levels)["blue"].kwh == 0


def test_the_level_at_both_ends_of_a_run() -> None:
    start, end = START + timedelta(hours=1), START + timedelta(hours=2)

    assert ends_of(_level(40, 45, 60), start, end) == (45, 60)
    assert ends_of(_level(40), start + timedelta(hours=3), end + timedelta(hours=3)) is None
