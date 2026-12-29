"""The timed rates of a typed-in tariff: the form for one, how it reads in a list, and what is
wrong with it. The timed import rates and the timed export prices share all of it."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

import voluptuous as vol
from homeassistant.helpers.selector import (
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
    TimeSelector,
)

from .manual import HOLIDAY_RULES, WEEKDAYS

NIGHT = {"name": "Night", "start": "23:00:00", "end": "08:00:00"}
EVENING_EXPORT = {"name": "Evening", "start": "16:00:00", "end": "21:00:00"}


def typed_period(user_input: dict[str, Any]) -> dict[str, Any]:
    """The rate as it is saved, without the fields left empty."""
    return {k: v for k, v in user_input.items() if k != "remove" and v not in ("", [], None)}


def period_problem(period: dict[str, Any], other_names: Sequence[str]) -> dict[str, str]:
    """Why a timed rate cannot join the others, as errors for the form."""
    if period["start"] == period["end"]:
        return {"base": "empty_period"}
    if period.get("name") in other_names:
        return {"name": "rate_name_used"}
    return {}


def timed_line(period: dict[str, Any]) -> str:
    start, end = period["start"][:5], period["end"][:5]
    days = f" ({', '.join(period['days'])})" if period.get("days") else ""
    return f"{period['name']}: {period['rate']:g}, {start}\u2013{end}{days}"


def timed_text(periods: list[dict[str, Any]]) -> str:
    return "\n".join(f"- {timed_line(p)}" for p in periods) or "-"


def pick_schema(periods: Sequence[dict[str, Any]]) -> Any:
    """Choose one of the timed rates, by its place in the list."""
    options = [
        SelectOptionDict(value=str(index), label=timed_line(period))
        for index, period in enumerate(periods)
    ]
    selector = SelectSelector(SelectSelectorConfig(options=options, mode=SelectSelectorMode.LIST))
    return vol.Schema({vol.Required("timed_rate", default="0"): selector})


def period_schema(given: dict[str, Any], per: str) -> Any:
    """The form of one timed rate, starting from *given*. Its price is for one *per*."""
    return vol.Schema(
        {
            vol.Required("name", default=given["name"]): str,
            vol.Required("rate", default=given.get("rate", 0.0)): NumberSelector(
                NumberSelectorConfig(
                    min=0, step="any", mode=NumberSelectorMode.BOX, unit_of_measurement=f"per {per}"
                )
            ),
            vol.Required("start", default=given["start"]): TimeSelector(),
            vol.Required("end", default=given["end"]): TimeSelector(),
            vol.Optional("days", default=given.get("days", [])): SelectSelector(
                SelectSelectorConfig(
                    options=list(WEEKDAYS), multiple=True, translation_key="weekday",
                    mode=SelectSelectorMode.DROPDOWN,
                )
            ),
            vol.Required("holidays", default=given.get("holidays", "normal")): SelectSelector(
                SelectSelectorConfig(
                    options=list(HOLIDAY_RULES), translation_key="holiday_rule",
                    mode=SelectSelectorMode.DROPDOWN,
                )
            ),
        }
    )


def change_schema(given: dict[str, Any], per: str) -> Any:
    """The same form with a switch that removes the rate."""
    return vol.Schema(
        {**period_schema(given, per).schema, vol.Required("remove", default=False): bool}
    )
