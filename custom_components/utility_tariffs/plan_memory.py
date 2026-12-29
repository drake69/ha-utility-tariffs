"""The plans a tariff followed before the one it follows now.

A household that changes plan or supplier keeps its meter history. Each earlier plan is kept with
the day it ended, so a bill from before the change is priced at the prices it was billed at, and
the bill period holding the change is priced in two parts.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from typing import Any

from utility_tariffs_lib.tariff import Revision, TariffDefinition

from .const import CONF_NAME, CONF_PAST_PLANS, CONF_SWITCH_DAY


@dataclass(frozen=True)
class PastPlan:
    """A plan followed before, as it stood on its last day."""

    until: date  # the first day on the plan that followed
    name: str
    definition: TariffDefinition
    prices_at: tuple[str, str] | None = None  # country and area its price feed is read for


def plans_to_remember(
    data: Mapping[str, Any], switch_day: date, keys: Sequence[str]
) -> list[dict[str, Any]]:
    """The past plans once the plan in *data*, held in *keys*, is replaced from *switch_day*.

    The one in force on the day before is kept up to *switch_day*. That is an earlier one when
    the same day, or an earlier one, is changed again.
    """
    day = switch_day.isoformat()
    rows = [dict(row) for row in data.get(CONF_PAST_PLANS, ())]
    kept = [row for row in rows if row[CONF_SWITCH_DAY] < day]
    before = next(
        (row for row in rows if row[CONF_SWITCH_DAY] >= day),
        {k: data[k] for k in keys if k in data},
    )
    if CONF_NAME not in before:
        return rows
    return [*kept, {**before, CONF_SWITCH_DAY: day}]


def definition_on(
    past: Sequence[PastPlan], current: TariffDefinition, day: date
) -> TariffDefinition:
    """The plan in force on *day*. *past* is the oldest first."""
    for plan in past:
        if day < plan.until:
            return plan.definition
    return current


def counted_since(past: Sequence[PastPlan], unit: str) -> date | None:
    """The first day the use may be read in *unit*, or None when every earlier plan counts in it.

    A plan per cubic metre prices what its days hold as cubic metres, so kWh never go there."""
    others = [plan.until for plan in past if plan.definition.unit != unit]
    return max(others, default=None)


def name_on(past: Sequence[PastPlan], current: str, day: date) -> str:
    """The name of the plan in force on *day*."""
    for plan in past:
        if day < plan.until:
            return plan.name
    return current


def plans_between(
    past: Sequence[PastPlan], current: Sequence[Revision], span: tuple[date, date]
) -> list[Revision]:
    """What to price each day from the first of *span* to the last under, the oldest first.

    *current* is the plan followed now, as one or more revisions in day order. Its days before
    the last change of plan go to the plan that was in force then.
    """
    first, last = span
    found: list[Revision] = []
    start = first
    for plan in past:
        if plan.until > start and start <= last:
            found.append(Revision(start, plan.definition))
            start = plan.until
    if start > last:
        return found
    held = [revision for revision in current if revision.first_day <= start]
    head = held[-1] if held else current[0]
    later = [r for r in current if start < r.first_day <= last]
    return [*found, Revision(start, head.definition), *later]
