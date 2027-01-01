"""The bill period the user chose, laid over the tariff's own dates."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal
from typing import TYPE_CHECKING, Any

from utility_tariffs_lib.tariff import (
    PeriodRules,
    TariffDefinition,
    bill_dates,
)

from .const import (
    CONF_BILL_DAYS,
    CONF_BILL_ENDS,
    CONF_BILL_FROM,
    CONF_BILL_MONTHS,
    CONF_BILL_START_DAY,
    CONF_BILL_START_MONTH,
    CONF_CONNECTED_LOAD,
    LOAD_NAMES,
)
from .price_windows import windows_mark, windows_of

if TYPE_CHECKING:
    from .coordinator import TariffData


def bill_starts(options: Mapping[str, Any]) -> tuple[date, ...]:
    """The first days known from real bills: the day after each saved last day, and the day bills
    of a number of days are counted from."""
    ends = [date.fromisoformat(end["last_day"]) for end in options.get(CONF_BILL_ENDS, ())]
    starts = {end + timedelta(days=1) for end in ends}
    if options.get(CONF_BILL_DAYS) and options.get(CONF_BILL_FROM):
        starts.add(date.fromisoformat(options[CONF_BILL_FROM]))
    return tuple(sorted(starts))


def dates_mark(options: Mapping[str, Any]) -> tuple[Any, ...]:
    """What the settings say of a bill, to tell when one priced before is out of date."""
    keys = (CONF_BILL_START_DAY, CONF_BILL_MONTHS, CONF_BILL_START_MONTH, CONF_BILL_DAYS)
    return (*(options.get(key) for key in keys), bill_starts(options), windows_mark(options))


def period_rules(options: Mapping[str, Any], is_holiday: Callable[[date], bool]) -> PeriodRules:
    """The saved bill dates as rules. A date the user left unset follows the tariff."""

    def chosen(key: str) -> int | None:
        value = options.get(key)
        return int(value) if value else None

    load = options.get(CONF_CONNECTED_LOAD)
    starts = bill_starts(options)
    return PeriodRules(
        start_day=chosen(CONF_BILL_START_DAY),
        months=chosen(CONF_BILL_MONTHS),
        start_month=chosen(CONF_BILL_START_MONTH),
        is_holiday=is_holiday,
        starts=starts,
        every_days=chosen(CONF_BILL_DAYS) if starts else None,
        load_kw=dict.fromkeys(LOAD_NAMES, Decimal(str(load))) if load else {},
    )


def plan_rules(options: Mapping[str, Any], data: TariffData) -> PeriodRules:
    """The saved bill dates, with the plan's holidays, the published prices held for it, the
    monthly peaks the meter measured and the hours its supplier announced at another price."""
    return replace(
        period_rules(options, data.is_holiday), series=data.series,
        month_peaks=data.month_peaks, one_offs=windows_of(options, data.part),
    )


def bill_bounds(definition: TariffDefinition, rules: PeriodRules, day: date) -> tuple[date, date]:
    """The first day of the bill that holds *day*, and the first day of the next one."""
    return bill_dates(definition, rules).bounds(day)
