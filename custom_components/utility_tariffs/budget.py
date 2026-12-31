"""The most a household means to spend on one bill, and whether this bill keeps to it.

Kept in the tariff's settings (`budget`) once the household gives it on the dashboard, and never
set otherwise. The bill so far and where it is heading are the ones the bill sensor shows.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING, Any

from .const import CONF_BUDGET
from .priced import projection_now, revised_bill_now
from .projection import projected_total

if TYPE_CHECKING:
    from .coordinator import TariffCoordinator

WITHIN, HEADING_OVER, OVER = "within", "heading_over", "over"


def budget_of(options: Mapping[str, Any]) -> float | None:
    saved = options.get(CONF_BUDGET)
    return None if saved is None else float(saved)


def budget_row(coordinator: TariffCoordinator) -> dict[str, Any] | None:
    """The budget against this bill, or None with no budget set or no bill yet.

    `left` is what remains once the bill is where it is heading, or where it is now while there is
    no pace to go by. Below zero is over."""
    amount = budget_of(coordinator.fuel.options)
    bill = None if amount is None else revised_bill_now(coordinator)
    if amount is None or bill is None:
        return None
    spent = float(bill.total)
    heading = projected_total(bill, projection_now(coordinator))
    left = round(amount - (spent if heading is None else heading), 2)
    verdict = OVER if spent > amount else HEADING_OVER if left < 0 else WITHIN
    return {
        "amount": amount,
        "spent": round(spent, 2),
        "heading": None if heading is None else round(heading, 2),
        "left": left,
        "verdict": verdict,
    }
