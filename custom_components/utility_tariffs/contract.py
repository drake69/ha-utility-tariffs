"""The day the household's own contract ends, and when to say so.

The store knows how long a plan's prices last, never when one household signed or for how long.
So the end is typed in (`contract_ends_on`), with how many days before it to be reminded. Nothing
that prices anything reads it.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any

from .const import CONF_CONTRACT_ENDS_ON, CONF_CONTRACT_REMINDER_DAYS, DEFAULT_REMINDER_DAYS


@dataclass(frozen=True)
class ContractEnd:
    """The last day of a contract and the day to be reminded of it."""

    day: date
    remind_on: date

    def days_left(self, today: date) -> int:
        """Whole days until the end. Zero on the day itself and after it."""
        return max((self.day - today).days, 0)

    def ended(self, today: date) -> bool:
        return today > self.day

    def ends_soon(self, today: date) -> bool:
        return self.remind_on <= today <= self.day


def contract_end(options: Mapping[str, Any]) -> ContractEnd | None:
    """The saved end of the contract, or None when it was left empty or is not a date."""
    raw = options.get(CONF_CONTRACT_ENDS_ON)
    try:
        day = date.fromisoformat(str(raw)) if raw else None
    except ValueError:
        return None
    if day is None:
        return None
    before = int(options.get(CONF_CONTRACT_REMINDER_DAYS) or DEFAULT_REMINDER_DAYS)
    return ContractEnd(day, day - timedelta(days=before))
