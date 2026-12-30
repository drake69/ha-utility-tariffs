"""The store's note on what a country is missing, in the home's language when the store has it."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

PAIRED = "paired"  # `complete_bill` of a country whose bill is a network and a supply plan


@dataclass(frozen=True)
class CountryStatus:
    """What the store says of a country. Every field is None when it says nothing."""

    availability: str | None = None  # "available" or "partial"
    reason: str | None = None  # what is missing, for a partial country
    whole_bill: bool | None = None  # whether the plan or the pair holds every charge on the bill


def status_of(row: dict[str, Any] | None, language: str, *, paired: bool) -> CountryStatus:
    """The status of the country in *row*, for a home on one plan or on a pair of plans.

    A partial country can still hold whole bills, when only suppliers or areas are missing. The
    store marks it with `complete_bill`: true for every plan, or "paired" when it takes a network
    plan and a supply plan together."""
    if not row:
        return CountryStatus()
    availability, complete = row.get("availability"), row.get("complete_bill")
    whole = availability == "available" or complete is True or (complete == PAIRED and paired)
    return CountryStatus(availability, reason_for(row, language), whole)


def reason_for(row: dict[str, Any] | None, language: str) -> str | None:
    """The country's own-language note when it matches the home language, else the English one.

    The store holds English plus at most one other language, so a home in any third language
    reads the English.
    """
    if not row:
        return None
    local = row.get("reason_local")
    if isinstance(local, dict) and local.get("text"):
        if language.lower().split("-")[0] == local.get("language"):
            return str(local["text"])
    reason = row.get("reason")
    return reason if isinstance(reason, str) and reason else None
