"""The fixed amount a household pays each month, and when its account is settled.

Kept in the tariff's settings (`payment`) once the household gives it on the dashboard, and never
set otherwise. A changed amount is kept with the day it began, so the payments made before it still
count as they were. The library counts them (`PaymentPlan`).
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, replace
from datetime import date, timedelta
from decimal import Decimal
from typing import TYPE_CHECKING, Any

from utility_tariffs_lib.tariff import Instalment, PaymentPlan, add_months

from .bill_ends import bounds_on
from .const import CONF_PAYMENT

if TYPE_CHECKING:
    from .coordinator import TariffData

NOT_THIS_YEAR = "payment_settles"
_MONTHS = 12


class PaymentRefused(ValueError):
    """A payment that cannot be saved. `key` names the reason, as the card words it."""

    def __init__(self, key: str) -> None:
        super().__init__(key)
        self.key = key


@dataclass(frozen=True)
class GivenPayment:
    """What the household typed. *balance* is None to go on counting from where it is."""

    amount: Decimal
    pay_day: int
    settles: date  # the next last day of the year the supplier settles
    balance: Decimal | None = None  # on the last bill, below zero when owed


def saved_plan(options: Mapping[str, Any]) -> PaymentPlan | None:
    """The payment as it was saved, or None when none is."""
    saved = options.get(CONF_PAYMENT)
    if not saved:
        return None
    return PaymentPlan(
        opened=date.fromisoformat(saved["opened"]),
        settles=date.fromisoformat(saved["settles"]),
        pay_day=saved["pay_day"],
        instalments=tuple(
            Instalment(date.fromisoformat(row["from"]), Decimal(str(row["amount"])))
            for row in saved["amounts"]
        ),
        opening=Decimal(str(saved["opening"])),
    )


def plan_on(options: Mapping[str, Any], today: date) -> PaymentPlan | None:
    """The payment for the year that holds *today*.

    A settlement repeats each year. Once its day has passed the account is taken to be settled, so
    the count begins again at nothing until the household gives the balance of its new bill."""
    plan = saved_plan(options)
    if plan is None or plan.settles >= today:
        return plan
    years = 1
    while add_months(plan.settles, _MONTHS * years) < today:
        years += 1
    opened = add_months(plan.settles, _MONTHS * (years - 1)) + timedelta(days=1)
    return replace(
        plan, opened=opened, settles=add_months(plan.settles, _MONTHS * years), opening=Decimal(0)
    )


def with_payment(
    data: TariffData, options: Mapping[str, Any], given: GivenPayment, today: date
) -> dict[str, Any]:
    """The settings with *given* saved. A balance counts from the first day of the bill that is
    running, as it is the one on the bill before."""
    if not today <= given.settles <= add_months(today, _MONTHS):
        raise PaymentRefused(NOT_THIS_YEAR)
    held = plan_on(options, today)
    if held is None or given.balance is not None:
        opened, opening = bounds_on(data, options, today)[0], given.balance or Decimal(0)
    else:
        opened, opening = held.opened, held.opening
    return {**options, CONF_PAYMENT: {
        "amounts": _amounts(held, given, today),
        "pay_day": given.pay_day,
        "settles": given.settles.isoformat(),
        "opened": opened.isoformat(),
        "opening": round(float(opening), 2),
    }}


def _amounts(held: PaymentPlan | None, given: GivenPayment, today: date) -> list[dict[str, Any]]:
    """Each amount with the day it began. The one in force is not repeated."""
    before = [] if held is None else [i for i in held.instalments if i.first_day < today]
    if not before or before[-1].amount != given.amount:
        before.append(Instalment(today, given.amount))
    return [
        {"from": row.first_day.isoformat(), "amount": round(float(row.amount), 2)}
        for row in before
    ]


def without_payment(options: Mapping[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in options.items() if key != CONF_PAYMENT}
