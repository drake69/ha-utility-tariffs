"""The bills and the saving every sensor reads, priced once for each refresh.

Pricing a bill period walks every half hour in it. Each sensor asked for its own, once for its
value and once for its attributes, so one refresh priced the same period many times. The
coordinator keeps what is asked for here until its listeners are next told to update, which is
whenever energy is booked, the plan is read again or a minute passes.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from decimal import Decimal
from typing import TYPE_CHECKING, Any

from homeassistant.util import dt as dt_util
from utility_tariffs_lib.tariff import MissingSeries, price_steps, priced_by_usage

from .bill import (
    bill_so_far,
    is_priced,
    last_bill,
    next_kwh_price_now,
    revised_bill_so_far,
)
from .bill_days import DaySavings
from .bill_period import period_rules
from .projection import Projection, from_the_grid, projection
from .rolling import WindowFigure, cost_over, saving_over, window_span
from .savings import Savings, battery_saving, saving_so_far
from .tier import TierPosition, tier_position

_LOGGER = logging.getLogger(__name__)

if TYPE_CHECKING:
    from utility_tariffs_lib.tariff import DateRange, PeriodBill, RevisedBill

    from .coordinator import TariffCoordinator


def _priced[T](coordinator: TariffCoordinator, name: str, work: Callable[[], T]) -> T | None:
    """What *work* prices, worked out once, or None while its published prices were not read."""

    def found() -> T | None:
        try:
            return work()
        except MissingSeries as err:
            _LOGGER.debug("%s of %s: %s", name, coordinator.data.definition.id, err)
            return None

    return coordinator.once(name, found)


def _shown[T: (PeriodBill, RevisedBill)](bill: T | None) -> T | None:
    """The bill, or None while over a day of its half hours wait for a published price."""
    return None if bill is None or not is_priced(bill) else bill


def bill_now(coordinator: TariffCoordinator) -> PeriodBill | None:
    """The bill so far under the plan followed now, or None with no meter or nothing to price."""
    accountant = coordinator.accountant
    if accountant is None:
        return None
    history, options = accountant.store.history, coordinator.fuel.options
    return _priced(
        coordinator,
        "bill", lambda: _shown(bill_so_far(history, coordinator.data, options, dt_util.now()))
    )


def import_price_now(coordinator: TariffCoordinator) -> Decimal | None:
    """The price of the next kWh where it depends on the kWh the bill period already holds.

    None when the price of the band is the answer: a tariff with no tier table, one on a price
    feed, or no import meter to count the period's kWh with.
    """
    accountant, data = coordinator.accountant, coordinator.data
    if accountant is None or data.on_a_feed or not priced_by_usage(data.definition.total):
        return None
    history, options = accountant.store.history, coordinator.fuel.options

    def work() -> Decimal | None:
        price = next_kwh_price_now(history, data, options, dt_util.now())
        bill = bill_now(coordinator)
        _LOGGER.debug(
            "Price of the next kWh on %s is %s: %s kWh counted in the bill period from %s",
            data.definition.id, price,
            None if bill is None else sum(bill.import_kwh_by_band.values()),
            None if bill is None else bill.first_day,
        )
        return price

    return coordinator.once("import_price", work)


def tier_now(coordinator: TariffCoordinator) -> TierPosition | None:
    """Where the bill period stands on a tier table, or None when the price has no steps.

    None as well with no import meter, on a price feed, or for a table the steps cannot describe.
    """
    bill = bill_now(coordinator)
    data = coordinator.data
    if bill is None or data.on_a_feed or not priced_by_usage(data.definition.total):
        return None
    now, options = dt_util.now(), coordinator.fuel.options

    def work() -> TierPosition | None:
        steps = price_steps(data.definition, now, period_rules(options, data.is_holiday))
        if steps is None:
            return None
        return tier_position(steps, sum(bill.import_kwh_by_band.values(), Decimal(0)))

    return coordinator.once("tier", work)


def revised_bill_now(coordinator: TariffCoordinator) -> RevisedBill | None:
    """The bill so far in the pieces it was billed in, or None."""
    accountant = coordinator.accountant
    if accountant is None:
        return None
    history, options = accountant.store.history, coordinator.fuel.options
    return _priced(
        coordinator,
        "revised_bill",
        lambda: _shown(revised_bill_so_far(history, coordinator.data, options, dt_util.now())),
    )


def last_bill_now(coordinator: TariffCoordinator) -> RevisedBill | None:
    """The bill of the period before this one, or None."""
    accountant = coordinator.accountant
    if accountant is None:
        return None
    history, options = accountant.store.history, coordinator.fuel.options
    return _priced(
        coordinator,
        "last_bill", lambda: last_bill(history, coordinator.data, options, dt_util.now())
    )


def saving_now(coordinator: TariffCoordinator) -> Savings | None:
    """The saving this bill period, or None without a house meter or a bill to show."""
    accountant = coordinator.accountant
    if accountant is None:
        return None
    history, options = accountant.store.history, coordinator.fuel.options
    return _priced(
        coordinator,
        "saving",
        lambda: None if revised_bill_now(coordinator) is None
        else saving_so_far(history, coordinator.data, options, dt_util.now()),
    )


def projection_now(coordinator: TariffCoordinator) -> Projection | None:
    """What the days left are heading to add to the bill, or None with no bill or no pace."""
    accountant, bill = coordinator.accountant, revised_bill_now(coordinator)
    if accountant is None or bill is None:
        return None
    history, options = accountant.store.history, coordinator.fuel.options
    return _priced(
        coordinator, "projection", lambda: projection(history, coordinator.data, options, bill)
    )


def projection_without_now(coordinator: TariffCoordinator) -> Projection | None:
    """The same had every kWh the home used come from the grid, or None with no house meter."""
    accountant, saving = coordinator.accountant, saving_now(coordinator)
    if accountant is None or saving is None:
        return None
    options, bill = coordinator.fuel.options, saving.without_system
    return _priced(
        coordinator, "projection_without",
        lambda: projection(
            from_the_grid(accountant.store.history, bill), coordinator.data, options, bill
        ),
    )


def daily_saving_now(coordinator: TariffCoordinator) -> list[dict[str, Any]]:
    """What each day of the bill so far cost, and would have cost without the system."""
    accountant, saving = coordinator.accountant, saving_now(coordinator)
    if accountant is None or saving is None:
        return []
    first = saving.actual.pieces[0][1]
    span = (first.priced_from or first.first_day, saving.actual.latest.through)
    history, options = accountant.store.history, coordinator.fuel.options
    return coordinator.once(
        "saving_daily",
        lambda: coordinator.held("day_savings", DaySavings).rows(
            history, coordinator.data, options, span
        ),
    )


def battery_saving_now(coordinator: TariffCoordinator) -> Decimal | None:
    """The battery's part of the saving this bill period, or None with no saving."""
    accountant, saving = coordinator.accountant, saving_now(coordinator)
    if accountant is None or saving is None:
        return None
    history, options = accountant.store.history, coordinator.fuel.options
    return _priced(
        coordinator,
        "battery_saving", lambda: battery_saving(history, coordinator.data, options, saving)
    )


def cost_window_now(coordinator: TariffCoordinator, days: int) -> WindowFigure | None:
    """The cost of the last *days* days, or None with no meter."""
    accountant = coordinator.accountant
    if accountant is None:
        return None
    history, options = accountant.store.history, coordinator.fuel.options
    return _priced(
        coordinator,
        f"cost_{days}",
        lambda: cost_over(history, coordinator.data, options, _window(coordinator, days)),
    )


def saving_window_now(coordinator: TariffCoordinator, days: int) -> WindowFigure | None:
    """The saving over the last *days* days, or None with no house meter or no house load."""
    accountant = coordinator.accountant
    if accountant is None:
        return None
    history, options = accountant.store.history, coordinator.fuel.options
    return _priced(
        coordinator,
        f"saving_{days}",
        lambda: saving_over(history, coordinator.data, options, _window(coordinator, days)),
    )


def _window(coordinator: TariffCoordinator, days: int) -> DateRange:
    return window_span(coordinator.data, dt_util.now(), days)
