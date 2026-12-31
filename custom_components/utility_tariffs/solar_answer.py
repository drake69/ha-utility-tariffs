"""What the dashboard card and the `get_solar_surplus` action say of the solar energy to spare."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any

from homeassistant.util import dt as dt_util

from .const import SERVICE_ELECTRICITY
from .solar_forecast import solar_of
from .solar_sensor import Outlook, advice_of, level_of, outlook_of, rows_of, worth_row
from .solar_surplus import Job, Placed, best_time, spare

if TYPE_CHECKING:
    from .coordinator import TariffCoordinator


def solar_answer(coordinator: TariffCoordinator) -> dict[str, Any] | None:
    """The figures ahead, `waiting` while the home's own use is not known, None with no forecast."""
    if coordinator.service != SERVICE_ELECTRICITY or not solar_of(coordinator).ready:
        return None
    outlook = outlook_of(coordinator)
    if outlook is None:
        return {"waiting": True}
    stretch = outlook.next
    return {
        "waiting": False,
        "left_today": spare(outlook.today),
        "tomorrow": spare(outlook.tomorrow),
        "level": level_of(outlook),
        "advice": advice_of(outlook),
        "next": None if stretch is None else {
            "start": _iso(stretch.start), "end": _iso(stretch.end), "kwh": stretch.kwh,
        },
        "worth": None if outlook.worth is None else worth_row(outlook.worth),
        "forecast": rows_of(outlook.rows),
    }


def placed_row(placed: Placed) -> dict[str, Any]:
    """When to run something, what it costs then, and how much of it is energy to spare."""
    return {
        "start": _iso(placed.start),
        "end": _iso(placed.end),
        "cost": round(placed.cost, 4),
        "saving": round(placed.saving, 4),
        "from_solar_kwh": placed.from_solar,
    }


def job_times(
    coordinator: TariffCoordinator, jobs: Sequence[tuple[str, float, int]]
) -> list[dict[str, Any]] | None:
    """The best start of each job with the sun counted, or None when nothing is to spare."""
    outlook = outlook_of(coordinator)
    if outlook is None or outlook.next is None:
        return None
    rows = []
    for name, kwh, hours in jobs:
        placed = place(coordinator, outlook, Job(kwh, timedelta(hours=hours)))
        if placed is not None:
            rows.append({"job": name, "kwh": kwh, **placed_row(placed)})
    return rows


def place(coordinator: TariffCoordinator, outlook: Outlook, job: Job) -> Placed | None:
    return best_time(outlook.rows, coordinator.data.slots, job)


def _iso(moment: datetime) -> str:
    return dt_util.as_local(moment).isoformat()
