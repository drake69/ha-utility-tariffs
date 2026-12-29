"""The share of the electricity imported that was used at cheap times, for a day, the bill period
and the last 30 days. Read from the half-hourly history, so a new plan shows it from the backfill.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import PERCENTAGE
from homeassistant.util import dt as dt_util
from utility_tariffs_lib.tariff import (
    DateRange,
    Revision,
    TariffDefinition,
    marginal_prices,
    price_stats,
    price_timeline,
)

from .cheap_share import RATINGS, CheapShare, add_shares, cheap_bands, cheap_share, share_rating
from .const import CHEAP_BAND, CHEAP_BELOW_AVERAGE, CONF_CHEAP_RULE
from .coordinator import TariffCoordinator, TariffData
from .entity import TariffEntity
from .plan_memory import plans_between
from .plan_reader import feed_names
from .priced import bill_now

LAST_DAYS = 30


@dataclass(frozen=True, kw_only=True)
class CheapShareDescription(SensorEntityDescription):
    """A cheap share over one range of days, ending today."""

    first_day: Callable[[TariffCoordinator, date], date | None]


def _today(_coordinator: TariffCoordinator, today: date) -> date:
    return today


def _last_days(_coordinator: TariffCoordinator, today: date) -> date:
    return today - timedelta(days=LAST_DAYS - 1)


def _bill_period(coordinator: TariffCoordinator, today: date) -> date | None:
    bill = bill_now(coordinator)
    return None if bill is None else bill.first_day


CHEAP_SHARE_SENSORS = (
    CheapShareDescription(
        key="cheap_share_today",
        translation_key="cheap_share_today",
        first_day=_today,
    ),
    CheapShareDescription(
        key="cheap_share_period",
        translation_key="cheap_share_period",
        first_day=_bill_period,
    ),
    CheapShareDescription(
        key="cheap_share_30_days",
        translation_key="cheap_share_30_days",
        first_day=_last_days,
        entity_registry_enabled_default=False,
    ),
)


def share_between(coordinator: TariffCoordinator, first: date, last: date) -> CheapShare | None:
    """The cheap share of the days from *first* to *last*, by the rule set in the options. Each
    day is judged by the plan and the prices in force on it."""
    accountant = coordinator.accountant
    data = coordinator.data
    if accountant is None or data.on_a_feed:
        return None  # a feed has no bands
    history = accountant.store.history
    shares = []
    for definition, days in _stretches(data, (first, last)):
        if feed_names([definition]):
            return None
        average = None
        if coordinator.fuel.options.get(CONF_CHEAP_RULE, CHEAP_BAND) == CHEAP_BELOW_AVERAGE:
            average = _average(data, definition, days.first)
            if average is None:
                return None
        cheap = cheap_bands(marginal_prices(definition).import_prices, average)
        recorded = history.between(days.first, days.through)
        shares.append(cheap_share(recorded, definition, data.is_holiday, cheap))
    return add_shares(shares)


def _stretches(
    data: TariffData, span: tuple[date, date]
) -> list[tuple[TariffDefinition, DateRange]]:
    """The days of *span* in runs, each with the prices in force on them."""
    first, last = span
    now = data.own_revisions or data.period_revisions or (Revision(first, data.definition),)
    plans = plans_between(data.past_plans, now, span)
    ends = [plan.first_day - timedelta(days=1) for plan in plans[1:]] + [last]
    return [
        (plan.definition, DateRange(plan.first_day, end))
        for plan, end in zip(plans, ends, strict=True)
    ]


def _average(data: TariffData, definition: TariffDefinition, day: date) -> Decimal | None:
    """The average price over a day: today for the prices in force now, else *day*."""
    if definition is data.definition:
        stats = data.day_stats(dt_util.now(), "import")
    else:
        zone = definition.timezone
        start, end = (
            datetime.combine(d, time.min, zone) for d in (day, day + timedelta(days=1))
        )
        slots = price_timeline([Revision(day, definition)], start, end, {}, data.is_holiday)
        stats = price_stats(slots, start, end, "import")
    return None if stats is None else stats.average


class CheapShareSensor(TariffEntity, SensorEntity):
    """Imported energy used in the tariff's cheapest band, as a share of all imported energy."""

    entity_description: CheapShareDescription
    _attr_native_unit_of_measurement = PERCENTAGE
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_suggested_display_precision = 0

    def __init__(self, coordinator: TariffCoordinator, description: CheapShareDescription) -> None:
        super().__init__(coordinator, description.key)
        self.entity_description = description

    def _share(self) -> CheapShare | None:
        """None when it cannot be worked out: no meter, or prices that come from a feed."""
        coordinator = self.coordinator
        today = dt_util.now().astimezone(coordinator.data.definition.timezone).date()
        first = self.entity_description.first_day(coordinator, today)
        return None if first is None else share_between(coordinator, first, today)

    @property
    def native_value(self) -> float | None:
        share = self._share()
        return None if share is None else round(share.percent, 1)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        share = self._share()
        if share is None:
            return None
        return {
            "cheap_kwh": round(share.cheap_kwh, 3),
            "imported_kwh": round(share.total_kwh, 3),
        }


class CheapRatingSensor(TariffEntity, SensorEntity):
    """A label for today's cheap share: very good, good, average or poor."""

    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = list(RATINGS)

    def __init__(self, coordinator: TariffCoordinator) -> None:
        super().__init__(coordinator, "cheap_use_rating")
        self._attr_translation_key = "cheap_use_rating"

    def _share(self) -> CheapShare | None:
        today = dt_util.now().astimezone(self.coordinator.data.definition.timezone).date()
        return share_between(self.coordinator, today, today)

    @property
    def native_value(self) -> str | None:
        """Unknown until something has been imported today, so an empty day is not 'poor'."""
        share = self._share()
        return None if share is None or share.total_kwh <= 0 else share_rating(share.percent)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        share = self._share()
        return None if share is None else {"cheap_share": round(share.percent, 1)}
