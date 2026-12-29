"""Which plan, at which prices, is in force on each day of a bill.

A bill period can hold a change of plan, a price change or a correction, and a home on a network
plan and a supply plan has two of everything. The figures for one day, the forecast of the bill,
the saving and the bill check all ask here, so they price a day as the bill does.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, replace
from datetime import date, timedelta
from typing import Any

from utility_tariffs_lib.tariff import (
    PeriodRules,
    Revision,
    TariffDefinition,
    bill_period_bounds,
)

from .bill import in_step, network_view, supply_view
from .bill_period import period_dates, plan_rules
from .coordinator import TariffData
from .plan_memory import plans_between


@dataclass(frozen=True)
class InForce:
    """What prices one bill period of one plan: its dates and the revisions in force in it."""

    rules: PeriodRules
    plans: tuple[Revision, ...]  # the oldest first, never empty

    def on(self, day: date) -> tuple[TariffDefinition, PeriodRules]:
        """What prices *day*, with the rules that count price steps from where its bill does."""
        held = [plan for plan in self.plans if plan.first_day <= day]
        revision = held[-1] if held else self.plans[0]
        return revision.definition, replace(self.rules, since=revision.first_day)


def views_of(
    data: TariffData, options: Mapping[str, Any]
) -> list[tuple[TariffData, Mapping[str, Any]]]:
    """Each plan the home is billed on, with its options: one, or the network and the supply."""
    if data.pair is None:
        return [(data, options)]
    shared = in_step(data, options)
    return [(network_view(data), shared), (supply_view(data), shared)]


def in_force(
    data: TariffData, options: Mapping[str, Any], day: date, today: date
) -> list[InForce]:
    """What prices the bill period that holds *day*, for each plan the home is billed on.

    A period that has ended is priced as the last bill is: the plan followed now at the prices it
    has today, or at the household's own rates on each day."""
    return [_plan_in_force(view, own, day, today) for view, own in views_of(data, options)]


def _plan_in_force(
    data: TariffData, options: Mapping[str, Any], day: date, today: date
) -> InForce:
    rules = plan_rules(options, data)
    start_day, months, start_month = period_dates(data.definition, rules)
    first, following = bill_period_bounds(start_day, day, months, start_month)
    ended = following <= today
    current = () if ended else data.period_revisions
    if not current and (ended or data.past_plans):
        current = data.own_revisions
    last = following - timedelta(days=1)
    plans = plans_between(
        data.past_plans, current or (Revision(first, data.definition),),
        (first, last if ended else min(last, today)),
    )
    start_day, months, start_month = period_dates(plans[-1].definition, rules)
    dated = replace(rules, start_day=start_day, months=months, start_month=start_month)
    return InForce(dated, tuple(plans))
