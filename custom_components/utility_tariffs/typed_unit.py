"""Own gas rates typed per MJ, as Australian and New Zealand bills print them.

The tariff library prices energy per kWh, so the rates are saved per kWh, with `typed_unit` saying
they were typed per MJ. The pages show them per MJ again when they are edited.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from decimal import Decimal
from typing import Any

from utility_tariffs_lib.tariffstore.units import (
    price_from_standard,
    price_to_standard,
    quantity_from_standard,
    quantity_to_standard,
)

from .const import CONF_TYPED_UNIT

_PRICES = ("base_rate", "export_rate")
_TIMED = ("periods", "export_periods")
_PLACES = 12  # so that a price typed, saved and read again is the same number

Convert = Callable[[Decimal, str, str], Decimal]


def as_saved(rates: Mapping[str, Any]) -> dict[str, Any]:
    """Rates as typed on the pages, per kWh."""
    return _converted(rates, price_to_standard, quantity_to_standard)


def as_typed(rates: Mapping[str, Any]) -> dict[str, Any]:
    """Saved rates in the unit they were typed in."""
    return _converted(rates, price_from_standard, quantity_from_standard)


def _converted(rates: Mapping[str, Any], price: Convert, amount: Convert) -> dict[str, Any]:
    """*rates* with each price and each use turned by *price* and *amount*. The daily charge, the
    levy, the percentages and the dates have no energy in them, so they stay."""
    unit = rates.get(CONF_TYPED_UNIT)
    if not unit:
        return dict(rates)

    def turned(value: Any, convert: Convert) -> float:
        return float(round(convert(Decimal(str(value)), unit, "energy"), _PLACES))

    out = {**rates, **{key: turned(rates[key], price) for key in _PRICES if key in rates}}
    for key in _TIMED:
        if key in rates:
            out[key] = [{**row, "rate": turned(row["rate"], price)} for row in rates[key]]
    if rates.get("tiers"):
        out["tiers"] = [
            {
                **row, "rate": turned(row["rate"], price),
                **({} if row.get("upto") is None else {"upto": turned(row["upto"], amount)}),
            }
            for row in rates["tiers"]
        ]
    return out
