"""What the panels make beyond the home's own use, and when to use it. Plain numbers, no home."""

from __future__ import annotations

from collections.abc import Callable
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest
from utility_tariffs_lib.tariff import PriceSlot
from utility_tariffs_lib.tariff.slots import SlotDay

from custom_components.utility_tariffs.solar_surplus import (
    Battery,
    HalfHour,
    Job,
    ahead,
    best_stretch,
    best_time,
    by_half_hour,
    on_day,
    spare,
    usual_charge,
    usual_use,
    worth_of,
)

DUBLIN = ZoneInfo("Europe/Dublin")
TEN = datetime(2026, 6, 15, 10, tzinfo=timezone.utc)
HALF = timedelta(minutes=30)


def _use(kwh: float) -> Callable[[datetime], float]:
    return lambda _moment: kwh


def _rows(*spare_kwh: float) -> list[HalfHour]:
    return [HalfHour(TEN + HALF * n, kwh, 0.0, kwh) for n, kwh in enumerate(spare_kwh)]


def _slots(*prices: tuple[str, str]) -> list[PriceSlot]:
    """A half hour for each pair of a price to buy and a price to sell."""
    return [
        PriceSlot(
            start=TEN + HALF * n, end=TEN + HALF * (n + 1), import_price=Decimal(buy),
            export_price=Decimal(sell), import_band="b", export_band="e",
        )
        for n, (buy, sell) in enumerate(prices)
    ]


def _day(day: int, **energy: float) -> SlotDay:
    """A whole recorded day of June 2026 with the same kWh in every half hour."""
    held = SlotDay(date(2026, 6, day), DUBLIN, seconds=[1800.0] * 48)
    for name, kwh in energy.items():
        group = held.loads if name in held.loads else held.flows
        group[name] = [kwh] * 48
    return held


def test_a_forecast_by_the_hour_is_spread_over_both_halves() -> None:
    assert by_half_hour([{TEN: 1000, TEN + HALF * 2: 400}]) == {
        TEN: 0.5, TEN + HALF: 0.5, TEN + HALF * 2: 0.2, TEN + HALF * 3: 0.2,
    }


def test_a_forecast_by_the_half_hour_keeps_its_half_hours() -> None:
    assert by_half_hour([{TEN: 1000, TEN + HALF: 400}]) == {TEN: 1.0, TEN + HALF: 0.4}


def test_two_roofs_are_added_and_a_sunrise_time_counts_for_its_hour() -> None:
    sunrise = TEN - timedelta(minutes=17)

    found = by_half_hour([{sunrise: 100, TEN: 1000}, {TEN: 600}])

    assert found[TEN] == pytest.approx(0.8)
    assert found[TEN - timedelta(hours=1)] == pytest.approx(0.05)


def test_the_usual_use_is_the_house_meter_on_the_same_kind_of_day() -> None:
    # 12 June 2026 is a Friday, 13 and 14 are the weekend.
    use = usual_use([_day(12, house=0.2), _day(13, house=0.6), _day(14, house=0.8)], None)

    assert use is not None
    assert use(datetime(2026, 6, 15, 10, tzinfo=timezone.utc)) == pytest.approx(0.2)
    assert use(datetime(2026, 6, 20, 10, tzinfo=timezone.utc)) == pytest.approx(0.7)


def test_days_kept_by_the_quarter_hour_give_the_same_use_and_charge() -> None:
    halves = [_day(n, **{"import": 0.1}) for n in (9, 10, 11)]
    for day in halves:
        day.soc_pct = [float(index) for index in range(48)]
    quarters = [day.by_slots_of(900) for day in halves]
    made = {day.day: [0.6] * 48 for day in halves}

    for days in (halves, quarters):
        use, charge = usual_use(days, made), usual_charge(days, 10.0)
        assert use is not None
        assert use(TEN) == pytest.approx(0.7)
        assert charge(TEN) == pytest.approx(2.1)  # 11:00 in Dublin, after 22 half hours


def test_a_home_with_no_house_meter_uses_what_it_bought_and_made_less_what_it_sold() -> None:
    flows = {"import": 0.1, "export": 0.3, "battery_charge": 0.2, "battery_discharge": 0.05}
    days = [_day(n, **flows) for n in (9, 10, 11)]
    made = {day.day: [0.6] * 48 for day in days}

    use = usual_use(days, made)

    assert use is not None
    assert use(TEN) == pytest.approx(0.25)


@pytest.mark.parametrize("made", [None, {}])
def test_nothing_is_said_while_the_homes_use_is_not_known(
    made: dict[date, list[float]] | None,
) -> None:
    assert usual_use([_day(9, house=0.2), _day(10, house=0.2)], made) is None  # too few days
    assert usual_use([_day(n, **{"import": 0.2}) for n in (9, 10, 11)], made) is None


def test_the_battery_is_filled_before_anything_is_to_spare_and_covers_the_evening() -> None:
    solar = {TEN: 1.0, TEN + HALF: 1.0, TEN + HALF * 4: 1.0}

    rows = ahead(solar, _use(0.2), Battery(4.0, 5.0), (TEN, TEN + HALF * 5))

    # 1 kWh of room takes 0.8 and then 0.2. An hour with no sun makes 0.4 of room again.
    assert [round(row.spare, 3) for row in rows] == [0.0, 0.6, 0.0, 0.0, 0.4]


def test_a_battery_charged_at_night_starts_the_next_day_as_it_usually_does() -> None:
    days = [_day(n) for n in (9, 10, 11)]
    for day in days:
        day.soc_pct = [90.0] * 48
    solar = {TEN: 0.2, TEN + HALF * 2: 1.0}

    rows = ahead(solar, _use(0.2), Battery(0.0, 5.0, usual_charge(days, 5.0)), (TEN, TEN + HALF * 3))

    assert rows[2].spare == pytest.approx(0.3)  # 4.5 of 5 kWh held, so 0.5 of the 0.8 fits
    assert usual_charge(days[:2], 5.0)(TEN) is None  # too few days to say
    assert usual_charge([], 5.0)(TEN) is None


def test_the_half_hour_under_way_is_the_first() -> None:
    rows = ahead({TEN: 1.0}, _use(0.2), Battery(), (TEN + timedelta(minutes=12), TEN + HALF * 2))

    assert [row.start for row in rows] == [TEN, TEN + HALF]
    assert rows[0].spare == pytest.approx(0.8)
    assert spare(on_day(rows, date(2026, 6, 15), DUBLIN)) == 0.8
    assert on_day(rows, date(2026, 6, 16), DUBLIN) == []


def test_the_best_stretch_is_the_run_with_the_most_to_spare() -> None:
    found = best_stretch(_rows(0.9, 0.0, 0.5, 0.05, 0.6, 0.6, 0.0))

    assert found is not None
    assert (found.start, found.end, found.kwh) == (TEN + HALF * 4, TEN + HALF * 6, 1.2)
    assert best_stretch(_rows(0.05, 0.0)) is None


def test_energy_to_spare_is_worth_using_only_above_what_selling_pays() -> None:
    poor = worth_of(_rows(1.0, 1.0, 0.0), _slots(("0.30", "0.05"), ("0.30", "0.15"), ("0.20", "0")))
    rich = worth_of(_rows(1.0, 0.0), _slots(("0.30", "0.25"), ("0.08", "0.25")))

    assert poor is not None and rich is not None
    assert (poor.use_it, poor.gain) == (True, pytest.approx(0.10))
    assert (rich.use_it, rich.gain) == (False, pytest.approx(-0.17))
    assert worth_of(_rows(0.0), _slots(("0.30", "0.05"))) is None


def test_a_job_runs_in_the_sun_when_selling_pays_little() -> None:
    prices = _slots(("0.30", "0.05"), ("0.30", "0.05"), ("0.30", "0.05"), ("0.10", "0.05"))

    placed = best_time(_rows(0.0, 0.8, 1.0, 0.0), prices, Job(2.0, HALF * 2))

    assert placed is not None
    assert placed.start == TEN + HALF
    assert placed.from_solar == 1.8
    assert placed.cost == pytest.approx(1.8 * 0.05 + 0.2 * 0.30)
    assert placed.saving == pytest.approx((0.8 * 0.05 + 1.2 * 0.30) - placed.cost)


def test_a_job_waits_for_a_cheap_hour_when_selling_pays_more() -> None:
    prices = _slots(("0.30", "0.25"), ("0.30", "0.25"), ("0.08", "0.25"))

    placed = best_time(_rows(1.0, 1.0, 0.0), prices, Job(1.0, HALF))

    assert placed is not None
    assert (placed.start, placed.from_solar) == (TEN + HALF * 2, 0.0)


def test_a_job_longer_than_the_prices_held_has_no_time() -> None:
    assert best_time(_rows(1.0, 1.0, 1.0), _slots(("0.3", "0.1")), Job(1.0, HALF * 2)) is None
