"""What the next twelve months are likely to cost, and whether a fixed monthly payment covers it.

The library forecasts the use from the same days last year and prices it (`cost_ahead`), and sets
the payment against it (`check_instalments`). This says which plans at which prices are in force on
each day, adds the two plans of a pair, and works it out once a day away from the event loop.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from typing import TYPE_CHECKING, Any, Literal

from homeassistant.core import callback
from homeassistant.util import dt as dt_util
from utility_tariffs_lib.tariff import (
    AccountCosts,
    CostAhead,
    CostRange,
    DateRange,
    InstalmentCheck,
    MissingLoad,
    MissingSeries,
    PaymentPlan,
    PeriodRules,
    Revision,
    SlotHistory,
    TooLittleUse,
    check_instalments,
    cost_ahead,
    cost_between,
)

from .bill import MAX_WAITING
from .bill_period import bill_bounds, dates_mark, plan_rules
from .discounts import with_discounts
from .in_force import views_of
from .payment import plan_on
from .plan_memory import plans_between
from .slot_length import half_hours_of

if TYPE_CHECKING:
    from .coordinator import TariffCoordinator, TariffData

_LOGGER = logging.getLogger(__name__)
DAYS_AHEAD = 365

type Reason = Literal["days", "prices", "load"]


@dataclass(frozen=True)
class Account:
    """What a payment is set against, with how much of the days behind it were recorded."""

    plan: PaymentPlan
    costs: AccountCosts
    days: int  # from the day the count began to yesterday
    days_recorded: int


@dataclass(frozen=True)
class YearAhead:
    """The forecast of a year, or the reason there is none."""

    today: date
    reason: Reason | None = None
    cost: CostRange | None = None
    basis: CostAhead | None = None  # of the plan followed, for what the use rests on
    account: Account | None = None

    @property
    def check(self) -> InstalmentCheck | None:
        account = self.account
        return None if account is None else check_instalments(
            account.plan, self.today, account.costs
        )


@dataclass(frozen=True)
class _Priced:
    """One plan the home is billed on, with everything that prices it from a day on."""

    revisions: tuple[Revision, ...]
    rules: PeriodRules


def _priced_from(
    data: TariffData, options: Mapping[str, Any], first: date, today: date
) -> list[_Priced]:
    """What prices each day from *first* to a year ahead, for each plan the home is billed on.

    The bill that holds *first* is priced from its own first day, so its plan is asked for too."""
    found = []
    for view, own in views_of(data, options):
        rules = plan_rules(own, view)
        start = bill_bounds(view.definition, rules, first)[0]
        dated = with_discounts(
            view.own_revisions or view.history or (Revision(start, view.definition),), own
        )
        known = [r for r in dated if r.first_day <= today] or [Revision(start, view.definition)]
        later = [r for r in view.revisions if r.first_day > today]
        span = (start, today + timedelta(days=DAYS_AHEAD))
        found.append(
            _Priced(tuple(plans_between(view.past_plans, [*known, *later], span)), rules)
        )
    return found


def _add(costs: list[CostAhead]) -> CostRange:
    """The plans of a pair price the same use, so their low figures go together."""
    return CostRange(
        sum((c.low for c in costs), Decimal(0)), sum((c.likely for c in costs), Decimal(0)),
        sum((c.high for c in costs), Decimal(0)),
    )


def _spent(history: SlotHistory, priced: list[_Priced], span: DateRange) -> tuple[Decimal, int]:
    """What the days behind cost, and how many of them were recorded."""
    costs = [cost_between(history, plan.revisions, span, plan.rules) for plan in priced]
    if any(half_hours_of(cost.unpriced) > MAX_WAITING for cost in costs):
        raise MissingSeries("too many of the days behind still wait for a published price")
    return sum((c.total for c in costs), Decimal(0)), costs[0].days_recorded


def year_ahead(
    history: SlotHistory, data: TariffData, options: Mapping[str, Any], today: date
) -> YearAhead:
    """The next twelve months from *today*, with the payment set against them if one is saved."""
    plan = plan_on(options, today)
    first = today if plan is None else min(plan.opened, today)
    try:
        priced = _priced_from(data, options, first, today)

        def ahead(through: date) -> list[CostAhead]:
            span = DateRange(today, through)
            return [cost_ahead(history, one.revisions, span, one.rules) for one in priced]

        year = ahead(today + timedelta(days=DAYS_AHEAD - 1))
        cost = _add(year)
        if plan is None:
            return YearAhead(today, cost=cost, basis=year[0])
        yesterday = today - timedelta(days=1)
        behind = DateRange(plan.opened, yesterday) if plan.opened < today else None
        spent, recorded = (Decimal(0), 0) if behind is None else _spent(history, priced, behind)
        costs = AccountCosts(spent, _add(ahead(plan.settles)), cost.likely)
        account = Account(plan, costs, 0 if behind is None else behind.days, recorded)
        return YearAhead(today, cost=cost, basis=year[0], account=account)
    except TooLittleUse:
        return YearAhead(today, reason="days")
    except MissingLoad:
        return YearAhead(today, reason="load")
    except MissingSeries as err:
        _LOGGER.debug("The year ahead waits for prices: %s", err)
        return YearAhead(today, reason="prices")


class YearKeeper:
    """The forecast of one tariff, worked out once a day and again when what it rests on changes.
    It prices years of half hours, so nothing is worked out until something asks to show it."""

    def __init__(self, coordinator: TariffCoordinator) -> None:
        self._coordinator = coordinator
        self._data: TariffData | None = None  # held, so that its identity cannot be another's
        self._mark: tuple[Any, ...] = ()
        self._one_at_a_time = asyncio.Lock()
        self._asked = False
        self.found: YearAhead | None = None

    def _today(self) -> date:
        return dt_util.now().astimezone(self._coordinator.data.definition.timezone).date()

    def _is_current(self) -> bool:
        return self._data is self._coordinator.data and self._mark == self._marked()

    def _marked(self) -> tuple[Any, ...]:
        options, today = self._coordinator.fuel.options, self._today()
        return today, dates_mark(options), plan_on(options, today)

    @callback
    def async_ask(self) -> None:
        """Work it out in the background if it is out of date, then tell the sensors."""
        coordinator = self._coordinator
        if self._asked or coordinator.accountant is None or self._is_current():
            return
        self._asked = True

        async def work() -> None:
            try:
                await self.async_read()
            finally:
                self._asked = False
            coordinator.async_update_listeners()

        coordinator.fuel.async_create_background_task(
            coordinator.hass, work(), "utility_tariffs year ahead"
        )

    async def async_read(self) -> YearAhead | None:
        """The forecast as things stand now, or None with no meter."""
        coordinator = self._coordinator
        async with self._one_at_a_time:
            accountant = coordinator.accountant
            if accountant is None:
                return None
            if not self._is_current():
                data, mark, held = coordinator.data, self._marked(), accountant.store.history
                # A copy without today, because today's energy changes every minute.
                days = held.between(date.min, mark[0] - timedelta(days=1))
                self.found = await coordinator.hass.async_add_executor_job(
                    year_ahead, SlotHistory.from_days(held.tz, days), data,
                    dict(coordinator.fuel.options), mark[0],
                )
                self._data, self._mark = data, mark
            return self.found


def year_of(coordinator: TariffCoordinator) -> YearKeeper:
    """The one keeper the card and the sensors share."""
    return coordinator.held("year_ahead", lambda: YearKeeper(coordinator))
