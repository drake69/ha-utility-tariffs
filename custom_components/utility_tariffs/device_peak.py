"""The devices that ran together when the home drew the most, on a plan that charges for it."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import timezone
from typing import TYPE_CHECKING

from .const import CONF_IMPORT_ENERGY
from .device_advice import Tip
from .device_costs import Hours
from .peak import averages_months, highest_this_bill, highest_this_month, watches_peaks

if TYPE_CHECKING:
    from .coordinator import TariffCoordinator

_BIG_KWH = 0.5  # in the hour of the peak


def together_at_peak(
    coordinator: TariffCoordinator, hours: Mapping[str, Hours]
) -> dict[str, Tip]:
    """What to say about the biggest device of the peak, when another big one ran beside it.

    The peak and its moment are the library's: the highest of this bill, or of this month on a
    plan that averages months.
    """
    if not coordinator.fuel.options.get(CONF_IMPORT_ENERGY) or not watches_peaks(coordinator):
        return {}
    averaged = averages_months(coordinator)
    peak = highest_this_month(coordinator) if averaged else highest_this_bill(coordinator)
    if peak is None or peak.kw <= 0:
        return {}
    at = peak.start.astimezone(timezone.utc)
    hour = at.replace(minute=0, second=0, microsecond=0)
    big = sorted(
        ((used[hour], device) for device, used in hours.items()
         if used.get(hour, 0.0) >= _BIG_KWH), reverse=True,
    )
    if len(big) < 2:  # noqa: PLR2004
        return {}
    return {big[0][1]: Tip("peak", None, {
        "kw": round(float(peak.kw), 1), "when": at.isoformat(), "other": big[1][1],
    })}
