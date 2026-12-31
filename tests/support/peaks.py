"""A store with a plan that charges for the average of the last months' peaks."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from tests.support.building import build_store
from tests.support.fixtures import flat, write_store


def peak_bill(**average: Any) -> dict[str, Any]:
    """A bill with 12 a kW a month on the highest half hour."""
    charge = {"kind": "demand", "window": "peak", "price": "12", **average}
    of = {"energy": {"kind": "energy_by_band", "round_bands": True}, "peak": charge}
    return {"total": {"kind": "sum", "of": of}}


def average_peak_store(root: Path) -> Path:
    """`peaky` charges the average of 12 months, each at least 2.5 kW, and `month` one month."""
    average = peak_bill(average_months=12, least_kw="2.5")
    folder = write_store(root, {
        "p/peaky/1.json": flat(bill=peak_bill()),
        "p/peaky/1.v2.json": flat(schema=2, bill=average),
        "p/month/1.json": flat(name="Month", bill=peak_bill()),
    })
    build_store(folder)
    return folder
