"""The devices that ran together when the home drew the most, on a plan that charges for it."""

from __future__ import annotations

from collections.abc import Iterable, Iterator, Mapping
from datetime import datetime, timedelta, timezone
from itertools import batched
from typing import TYPE_CHECKING

from homeassistant.util import dt as dt_util
from utility_tariffs_lib.tariff import SlotDay
from utility_tariffs_lib.tariff.defaults import SLOT_SECONDS

from .const import CONF_IMPORT_ENERGY
from .device_advice import Tip
from .device_costs import Hours
from .peak import averages_months, highest_this_month, peak_now, watches_peaks

if TYPE_CHECKING:
    from utility_tariffs_lib.tariff import PeakWatch, SlotHistory

    from .coordinator import TariffCoordinator

_BIG_KWH = 0.5  # in the hour of the peak
_CLOSE = 0.01
_SLOT = timedelta(seconds=SLOT_SECONDS)
_LONGEST_BILL = timedelta(days=62)


def together_at_peak(
    coordinator: TariffCoordinator, hours: Mapping[str, Hours]
) -> dict[str, Tip]:
    """What to say about the biggest device of the peak, when another big one ran beside it.

    The peak is the library's. This only finds the moment it was drawn, and says nothing when no
    recorded moment matches it.
    """
    accountant = coordinator.accountant
    if accountant is None or not coordinator.fuel.options.get(CONF_IMPORT_ENERGY) \
            or not watches_peaks(coordinator) or (now := peak_now(coordinator)) is None:
        return {}
    if averages_months(coordinator):  # its peaks are raised to a minimum, or the meter's own
        month = highest_this_month(coordinator)
        top, at = (float(month.kw), month.start.astimezone(timezone.utc)) if month else (0.0, None)
    else:
        top, at = _moment(now.watch, accountant.store.history)
    if at is None or top <= 0:
        return {}
    hour = at.replace(minute=0, second=0, microsecond=0)
    big = sorted(
        ((used[hour], device) for device, used in hours.items()
         if used.get(hour, 0.0) >= _BIG_KWH), reverse=True,
    )
    if len(big) < 2:  # noqa: PLR2004
        return {}
    return {big[0][1]: Tip("peak", None, {
        "kw": round(top, 1), "when": at.isoformat(), "other": big[1][1],
    })}


def _moment(watch: PeakWatch, history: SlotHistory) -> tuple[float, datetime | None]:
    """The highest peak of the bill and when it was drawn, None when no moment matches it."""
    slots = max(round((watch.interval_end - watch.interval_start) / _SLOT), 1)
    top = float(watch.peaks_kw[0]) if watch.peaks_kw else 0.0
    today = dt_util.now().date()
    days = history.between(today - _LONGEST_BILL, today)
    return top, next((at for at, kw in _powers(days, slots) if abs(kw - top) < _CLOSE), None)


def _powers(days: Iterable[SlotDay], slots: int) -> Iterator[tuple[datetime, float]]:
    """The average power bought in each interval, the latest day first."""
    for day in sorted(days, key=lambda day: day.day, reverse=True):
        begin = day.start.astimezone(timezone.utc)
        for index, used in enumerate(batched(day.flows["import"], slots, strict=False)):
            yield begin + _SLOT * slots * index, sum(used) / (slots * _SLOT / timedelta(hours=1))
