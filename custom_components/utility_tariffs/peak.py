"""Whether the power being drawn now is about to raise a charge set by the highest power.

The maths is the library's `peak_watch`. This reads the meter and the plan followed for it.
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from decimal import Decimal
from typing import TYPE_CHECKING, Any

from homeassistant.util import dt as dt_util
from utility_tariffs_lib.tariff import (
    MissingLoad,
    PeakWatch,
    StepBillLength,
    has_peak_charge,
    peak_watch,
)

from .bill import in_step
from .bill_period import period_rules
from .const import CONF_IMPORT_ENERGY, CONF_PEAK_LIMIT, DEFAULT_PEAK_LIMIT, SERVICE_ELECTRICITY

if TYPE_CHECKING:
    from utility_tariffs_lib.tariff import TariffDefinition

    from .coordinator import TariffCoordinator, TariffData

PEAK_KEYS = {
    "binary_sensor": "peak_demand_warning",
    "sensor": "peak_demand",
    "number": CONF_PEAK_LIMIT,
}


@dataclass(frozen=True)
class PeakNow:
    """The peak charge the interval in progress costs most on, and the limit the user set."""

    watch: PeakWatch
    limit_kw: Decimal

    @property
    def warns(self) -> bool:
        return self.watch.extra_cost > 0 and self.watch.heading_kw > self.limit_kw

    @property
    def stay_under_kw(self) -> Decimal | None:
        """The power for the rest of the interval that raises no warning, None for any power."""
        free = self.watch.free_kw
        return None if free is None else self.watch.power_to_end_at(max(free, self.limit_kw))


def _plans(data: TariffData) -> Iterator[TariffDefinition]:
    """The plans followed: one, or the network and the supply plan of a pair."""
    yield data.definition
    if data.pair is not None:
        yield data.pair.definition


def watches_peaks(coordinator: TariffCoordinator) -> bool:
    """Whether the plan charges for a peak and an import meter is there to see one."""
    return (
        coordinator.service == SERVICE_ELECTRICITY
        and coordinator.accountant is not None
        and any(has_peak_charge(plan) for plan in _plans(coordinator.data))
    )


def limit_of(options: Mapping[str, Any]) -> Decimal:
    return Decimal(str(options.get(CONF_PEAK_LIMIT, DEFAULT_PEAK_LIMIT)))


def peak_now(coordinator: TariffCoordinator) -> PeakNow | None:
    """Where the peak charge stands, or None when the bill cannot be priced."""
    now = dt_util.now().replace(second=0, microsecond=0)
    # The answer moves with the clock, so it is kept for the minute and not until energy is booked.
    return coordinator.once(f"peak {now.isoformat()}", lambda: _worked_out(coordinator))


def _worked_out(coordinator: TariffCoordinator) -> PeakNow | None:
    accountant, data = coordinator.accountant, coordinator.data
    if accountant is None:
        return None
    options = coordinator.fuel.options
    dates = options if data.pair is None else in_step(data, options)
    rules = period_rules(dates, data.is_holiday)
    # A meter that reports seldom shows no power, so only the energy already counted is used.
    power = Decimal(str(accountant.steady_power_kw(CONF_IMPORT_ENERGY) or 0))
    try:
        found = [
            watch
            for plan in _plans(data)
            for watch in peak_watch(accountant.store.history, plan, dt_util.now(), power, rules)
        ]
    except (MissingLoad, StepBillLength):
        return None
    if not found:
        return None
    return PeakNow(max(found, key=lambda watch: watch.extra_cost), limit_of(options))
