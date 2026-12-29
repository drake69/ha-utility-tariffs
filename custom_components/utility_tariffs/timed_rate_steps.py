"""The pages that add, change and remove the timed rates of a typed-in tariff.

The timed import rates and, for electricity, the timed export prices each have a menu, a page to
add one, a list to pick from and a page to change or remove one. The pages work the same way.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from homeassistant.config_entries import ConfigFlowContext, ConfigFlowResult
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowHandler

from .const import CONF_NAME, SERVICE_ELECTRICITY
from .manual import problem_with
from .timed_rates import (
    EVENING_EXPORT,
    NIGHT,
    change_schema,
    period_problem,
    period_schema,
    pick_schema,
    timed_text,
    typed_period,
)
from .units import shown_unit


@dataclass(frozen=True)
class _Kind:
    """One list of timed rates: where it is saved, its menu, and what a new one starts from."""

    key: str
    step: str  # the menu, which the other step ids of the list start with
    start: dict[str, Any]


IMPORT = _Kind("periods", "manual", NIGHT)
EXPORT = _Kind("export_periods", "manual_export", EVENING_EXPORT)


class TimedRateSteps(FlowHandler[ConfigFlowContext, ConfigFlowResult, str]):
    """The timed rates of the own rates being typed, held in `_manual`."""

    hass: HomeAssistant
    _service: str
    _manual: dict[str, Any]
    _picked_rate: int
    _price_unit: str

    async def async_step_manual_more(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """The timed rates so far: add one such as a night rate, change one, or finish."""
        change = ["manual_pick"] if self._manual["periods"] else []
        export = ["manual_export"] if self._service == SERVICE_ELECTRICITY else []
        return self.async_show_menu(
            step_id="manual_more",
            menu_options=["manual_period", *change, *export, "manual_done"],
            description_placeholders={"timed": timed_text(self._manual["periods"])},
        )

    async def async_step_manual_period(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        return await self._add_page(IMPORT, user_input)

    async def async_step_manual_pick(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Which timed rate to change or remove."""
        return await self._pick_page(IMPORT, user_input)

    async def async_step_manual_change(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        return await self._change_page(IMPORT, user_input)

    async def async_step_manual_export(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """The timed export prices so far: add one, change one, or go back."""
        periods = self._periods(EXPORT)
        change = ["manual_export_pick"] if periods else []
        return self.async_show_menu(
            step_id="manual_export",
            menu_options=["manual_export_period", *change, "manual_more"],
            description_placeholders={"timed": timed_text(periods)},
        )

    async def async_step_manual_export_period(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        return await self._add_page(EXPORT, user_input)

    async def async_step_manual_export_pick(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Which timed export price to change or remove."""
        return await self._pick_page(EXPORT, user_input)

    async def async_step_manual_export_change(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        return await self._change_page(EXPORT, user_input)

    async def _add_page(
        self, kind: _Kind, user_input: dict[str, Any] | None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            errors = self._keep(kind, [*self._periods(kind), typed_period(user_input)], -1)
            if not errors:
                return await self._menu(kind)
        return self.async_show_form(
            step_id=f"{kind.step}_period",
            data_schema=period_schema(
                {**kind.start, **(user_input or {})}, shown_unit(self._price_unit)
            ),
            errors=errors,
            last_step=False,
        )

    async def _pick_page(
        self, kind: _Kind, user_input: dict[str, Any] | None
    ) -> ConfigFlowResult:
        if user_input is not None:
            self._picked_rate = int(user_input["timed_rate"])
            return await self._change_page(kind, None)
        return self.async_show_form(
            step_id=f"{kind.step}_pick",
            data_schema=pick_schema(self._periods(kind)),
            last_step=False,
        )

    async def _change_page(
        self, kind: _Kind, user_input: dict[str, Any] | None
    ) -> ConfigFlowResult:
        """Change the picked rate, or remove it."""
        periods = self._periods(kind)
        errors: dict[str, str] = {}
        if user_input is not None:
            if user_input["remove"]:
                del periods[self._picked_rate]
                self._manual = {**self._manual, kind.key: periods}
                return await self._menu(kind)
            periods[self._picked_rate] = typed_period(user_input)
            errors = self._keep(kind, periods, self._picked_rate)
            if not errors:
                return await self._menu(kind)
        given = user_input or periods[self._picked_rate]
        return self.async_show_form(
            step_id=f"{kind.step}_change", errors=errors, last_step=False,
            data_schema=change_schema(given, shown_unit(self._price_unit)),
        )

    async def _menu(self, kind: _Kind) -> ConfigFlowResult:
        if kind is EXPORT:
            return await self.async_step_manual_export()
        return await self.async_step_manual_more()

    def _periods(self, kind: _Kind) -> list[dict[str, Any]]:
        return list(self._manual.get(kind.key, ()))

    def _keep(
        self, kind: _Kind, periods: list[dict[str, Any]], typed: int
    ) -> dict[str, str]:
        """Keep the list whose rate at *typed* is new, or say why not, as errors for the form."""
        others = [p["name"] for p in periods if p is not periods[typed]]
        if kind is IMPORT:
            others.append(self._manual["base_rate_name"])
        if errors := period_problem(periods[typed], others):
            return errors
        rates = {**self._manual, kind.key: periods}
        if problem_with(rates, rates[CONF_NAME], self.hass.config.currency):
            return {"base": "invalid_tariff"}
        self._manual = rates
        return {}
