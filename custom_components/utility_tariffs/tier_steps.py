"""The pages for the price steps of a utility of your own: a price that changes with the use.

A step starts after a number of units used in the bill period and gives the price from there.
The base price covers the units before the first step. Both are in the unit of the utility, so a
step never carries a unit of its own. Steps and timed rates cannot be on the same prices.

  rate_tiers     a menu of the price steps of a dated change, reached by a switch on its form
  rate_tier_add  one price step
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import date
from typing import Any

import voluptuous as vol
from homeassistant.data_entry_flow import FlowHandler
from homeassistant.helpers.selector import (
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
)

from .manual import problem_with, steps_of, tiers_from, with_changes
from .plan_steps import _schema

STEP_KEYS = ("after", "rate")


def step_schema(given: Mapping[str, Any], unit: str, currency: str) -> Any:
    """The form of one price step, the amounts shown in the utility's *unit*."""
    box = NumberSelectorMode.BOX
    return _schema(
        {
            vol.Required("after", default=given.get("after", 0.0)): NumberSelector(
                NumberSelectorConfig(min=0, step="any", mode=box, unit_of_measurement=unit)
            ),
            vol.Required("rate", default=given.get("rate", 0.0)): NumberSelector(
                NumberSelectorConfig(
                    min=0, step="any", mode=box, unit_of_measurement=f"{currency}/{unit}"
                )
            ),
        }
    )


def with_step(rates: Mapping[str, Any], step: Mapping[str, Any]) -> dict[str, Any]:
    """*rates* with one more price step on its tier table."""
    steps = [*steps_of(rates), {key: float(step[key]) for key in STEP_KEYS}]
    return with_changes(rates, {"tiers": tiers_from(float(rates["base_rate"]), steps)})


def steps_text(steps: Sequence[Mapping[str, float]], unit: str) -> str:
    """The price steps as lines of a menu, the lowest first."""
    ordered = sorted(steps, key=lambda step: step["after"])
    return "\n".join(f"After {s['after']:g} {unit}: {s['rate']:g}" for s in ordered) or "None"


class RateTierSteps(FlowHandler[Any, Any, Any]):
    """The price steps of one dated change. The pages of the dated rates take it from here."""

    hass: Any
    _tier_ask: dict[str, Any]
    _steps: list[dict[str, float]]

    def _data_so_far(self) -> dict[str, Any]:
        raise NotImplementedError

    def _held(self, moved_from: date | None) -> dict[str, Any]:
        raise NotImplementedError

    def _unit(self) -> str:
        raise NotImplementedError

    async def _tiers_ready(self, day: date, given: dict[str, Any], old: date | None) -> Any:
        raise NotImplementedError

    def _tiered(self) -> dict[str, Any]:
        """What the form gave, with the price steps as they stand put on it."""
        given = self._tier_ask["given"]
        return {**given, "tiers": tiers_from(float(given["base_rate"]), self._steps)}

    async def async_step_rate_tiers(self, user_input: dict[str, Any] | None = None) -> Any:
        options = ["rate_tier_add", "rate_tier_done"]
        if self._steps:
            options.insert(1, "rate_tier_clear")
        return self.async_show_menu(
            step_id="rate_tiers", menu_options=options,
            description_placeholders={"tiers": steps_text(self._steps, self._unit())},
        )

    async def async_step_rate_tier_clear(self, user_input: dict[str, Any] | None = None) -> Any:
        self._steps = []
        return await self.async_step_rate_tiers()

    async def async_step_rate_tier_add(self, user_input: dict[str, Any] | None = None) -> Any:
        errors: dict[str, str] = {}
        if user_input is not None:
            ask = self._tier_ask
            held = with_changes(self._held(ask["old"]), self._tiered())
            trial = with_step(held, user_input)
            if trial.get("periods"):
                errors["base"] = "timed_or_tiers"
            elif problem_with(trial, "check", self.hass.config.currency):
                errors["base"] = "invalid_tariff"
            else:
                self._steps = steps_of(trial)
                return await self.async_step_rate_tiers()
        return self.async_show_form(
            step_id="rate_tier_add",
            data_schema=step_schema(user_input or {}, self._unit(), self.hass.config.currency),
            errors=errors, last_step=False,
        )

    async def async_step_rate_tier_done(self, user_input: dict[str, Any] | None = None) -> Any:
        ask = self._tier_ask
        return await self._tiers_ready(ask["day"], self._tiered(), ask["old"])
