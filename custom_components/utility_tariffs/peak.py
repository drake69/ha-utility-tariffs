"""Whether the power being drawn now is about to raise a charge set by the highest power.

The maths is the library's `peak_watch`. This reads the meter and the plan followed for it.
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import TYPE_CHECKING, Any

from homeassistant.util import dt as dt_util
from utility_tariffs_lib.tariff import (
    MissingLoad,
    PeakInterval,
    PeakWatch,
    StepBillLength,
    has_peak_charge,
    highest_intervals,
    peak_watch,
)
from utility_tariffs_lib.tariff.definition_parse import averaged_demands

from .bill import in_step
from .bill_period import bill_bounds, plan_rules
from .const import CONF_IMPORT_ENERGY, CONF_PEAK_LIMIT, DEFAULT_PEAK_LIMIT, SERVICE_ELECTRICITY

if TYPE_CHECKING:
    from utility_tariffs_lib.tariff import TariffDefinition

    from .coordinator import TariffCoordinator, TariffData

@dataclass(frozen=True)
class PeakNow:
    """The peak charge the interval in progress costs most on, and the limit the user set."""

    watch: PeakWatch
    limit_kw: Decimal

    @property
    def extra_cost(self) -> Decimal:
        """What the interval adds to this bill and, on an average of months, to later ones."""
        return _cost_of(self.watch)

    @property
    def warns(self) -> bool:
        return self.extra_cost > 0 and self.watch.heading_kw > self.limit_kw

    @property
    def stay_under_kw(self) -> Decimal | None:
        """The power for the rest of the interval that raises no warning, None for any power."""
        free = self.watch.free_kw
        return None if free is None else self.watch.power_to_end_at(max(free, self.limit_kw))


def _cost_of(watch: PeakWatch) -> Decimal:
    return watch.extra_cost + watch.later_cost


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
    rules = plan_rules(dates, data)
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
    return PeakNow(max(found, key=_cost_of), limit_of(options))


def averages_months(coordinator: TariffCoordinator) -> bool:
    """Whether a plan followed charges for the average of several months' peaks, which is what the
    meter's own monthly peak is for."""
    return coordinator.service == SERVICE_ELECTRICITY and any(
        averaged_demands(plan.total) for plan in _plans(coordinator.data)
    )


def highest_today(coordinator: TariffCoordinator) -> PeakInterval | None:
    today = _today(coordinator)
    return coordinator.once(f"peak day {today}", lambda: _highest(coordinator, today))


def highest_this_month(coordinator: TariffCoordinator) -> PeakInterval | None:
    today = _today(coordinator)
    return coordinator.once(
        f"peak month {today}", lambda: _highest(coordinator, today.replace(day=1))
    )


def highest_this_bill(coordinator: TariffCoordinator) -> PeakInterval | None:
    data, options, today = coordinator.data, coordinator.fuel.options, _today(coordinator)
    dates = options if data.pair is None else in_step(data, options)
    first, _next = bill_bounds(data.definition, plan_rules(dates, data), today)
    return coordinator.once(f"peak bill {today}", lambda: _highest(coordinator, first))


def measured_this_month(coordinator: TariffCoordinator) -> Decimal | None:
    """The peak of this month by the meter's own count, None when it gives none."""
    return coordinator.data.month_peaks.get(_today(coordinator).replace(day=1))


def _today(coordinator: TariffCoordinator) -> date:
    return dt_util.now().astimezone(coordinator.data.definition.timezone).date()


def _highest(coordinator: TariffCoordinator, first: date) -> PeakInterval | None:
    """The busiest interval from *first* to now that a charge of the plan counts, None when
    nothing was recorded in one."""
    if coordinator.accountant is None:
        return None
    data = coordinator.data
    days = coordinator.accountant.store.history.between(first, _today(coordinator))
    found = [
        interval
        for plan in _plans(data)
        for interval in highest_intervals(days, plan, data.is_holiday).values()
    ]
    return max(found, key=lambda interval: interval.kw, default=None)
