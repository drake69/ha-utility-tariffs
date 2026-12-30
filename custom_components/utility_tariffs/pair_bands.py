"""The import bands of the plan or plans a home is billed on, and what a kWh costs in each.

A home on a network plan and a supply plan pays both prices added, so its bands are the network
bands and the supply bands that meet: a cheap night on one plan can be a dear hour on the other.
With one plan they are the bands of that plan. No price is multiplied by energy here.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal

from utility_tariffs_lib.tariff import (
    DateRange,
    Revision,
    TariffDefinition,
    band_at,
    marginal_prices,
)
from utility_tariffs_lib.tariff.defaults import SLOT_SECONDS

from .coordinator import TariffData
from .pair import BAND_JOIN

_SLOT = timedelta(seconds=SLOT_SECONDS)
WEEK_DAYS = 7


@dataclass(frozen=True)
class Bands:
    """The price of one more kWh in each import band, and the band in force at a moment."""

    prices: Mapping[str, Decimal]
    band_of: Callable[[datetime], str]


def bands_now(data: TariffData, today: date) -> Bands:
    """The bands of the prices in force today, over the week that ends then."""
    plans = [data.definition] if data.pair is None else [data.definition, data.pair.definition]
    return bands_of(plans, data.is_holiday, DateRange(today, today))


def bands_of(
    plans: Sequence[TariffDefinition], is_holiday: Callable[[date], bool], span: DateRange
) -> Bands:
    """The bands of one plan, or of a network plan and a supply plan.

    For two plans only the bands that meet count, over *span* and at least the week that ends
    with it, so a pair of bands that is never in force together is not taken for the cheapest.
    """
    if len(plans) == 1:
        plan = plans[0]
        return Bands(
            marginal_prices(plan).import_prices, lambda moment: band_at(plan, moment, is_holiday)
        )
    network, supply = plans
    parts = [marginal_prices(plan).import_prices for plan in plans]

    def met(moment: datetime) -> tuple[str, str]:
        return band_at(network, moment, is_holiday), band_at(supply, moment, is_holiday)

    found = dict.fromkeys(met(moment) for moment in _half_hours(network, span))
    many = len({band for _, band in found}) > 1
    names = {pair: BAND_JOIN.join(pair) if many else pair[0] for pair in found}
    prices = {names[pair]: parts[0][pair[0]] + parts[1][pair[1]] for pair in found}
    return Bands(prices, lambda moment: names.get(pair := met(moment), BAND_JOIN.join(pair)))


def _half_hours(plan: TariffDefinition, span: DateRange) -> list[datetime]:
    first = min(span.first, span.through - timedelta(days=WEEK_DAYS - 1))
    moment, end = (
        datetime.combine(day, time.min, plan.timezone).astimezone(timezone.utc)
        for day in (first, span.through + timedelta(days=1))
    )
    return [moment + _SLOT * index for index in range(int((end - moment) / _SLOT))]


def revisions_met(
    network: Sequence[Revision], supply: Sequence[Revision]
) -> list[tuple[date, tuple[TariffDefinition, TariffDefinition]]]:
    """Each day either plan's prices changed, with the prices of both plans from then on. It
    starts where both plans have prices."""
    if not network or not supply:
        return []
    begins = max(network[0].first_day, supply[0].first_day)
    days = {begins, *(r.first_day for r in (*network, *supply) if r.first_day > begins)}
    return [(day, (_held(network, day), _held(supply, day))) for day in sorted(days)]


def _held(revisions: Sequence[Revision], day: date) -> TariffDefinition:
    return [r for r in revisions if r.first_day <= day][-1].definition
