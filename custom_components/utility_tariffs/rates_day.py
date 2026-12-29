"""The page that asks when changed own rates start, shared by Reconfigure and Configure.

Typed rates keep one unique id whatever their prices, so a change of price has to be noticed here
for earlier days to keep the old ones.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date
from typing import Any

import voluptuous as vol
from homeassistant.config_entries import ConfigFlowResult
from homeassistant.data_entry_flow import FlowHandler
from homeassistant.helpers.selector import DateSelector
from homeassistant.util import dt as dt_util

from .const import CONF_NAME, CONF_SWITCH_DAY


def prices_differ(saved: Mapping[str, Any], typed: Mapping[str, Any]) -> bool:
    """Whether two sets of own rates price differently. A name or a bill start day does not."""

    def priced(rates: Mapping[str, Any]) -> dict[str, Any]:
        return {k: v for k, v in rates.items() if k not in (CONF_NAME, "bill_start_day")}

    return priced(saved) != priced(typed)


class RatesDaySteps(FlowHandler[Any, Any, Any]):
    """Ask the first day of changed rates. A flow says what to do with the answer."""

    async def _rates_day_chosen(self, day: date | None) -> ConfigFlowResult:
        """Go on. *day* is the first day of the new rates, or None to use them for every day."""
        raise NotImplementedError

    async def async_step_rates_day(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        today = dt_util.now().date()
        errors: dict[str, str] = {}
        if user_input is not None:
            day = date.fromisoformat(user_input[CONF_SWITCH_DAY])
            if user_input["correction"]:
                return await self._rates_day_chosen(None)
            if day <= today:
                return await self._rates_day_chosen(day)
            errors[CONF_SWITCH_DAY] = "day_in_future"
        given = user_input or {}
        fields: Any = {
            vol.Required(CONF_SWITCH_DAY, default=given.get(CONF_SWITCH_DAY, today.isoformat())):
                DateSelector(),
            vol.Required("correction", default=given.get("correction", False)): bool,
        }
        schema: Any = vol.Schema(fields)  # probatio or voluptuous, by Home Assistant release
        return self.async_show_form(  # type: ignore[no-any-return]
            step_id="rates_day", data_schema=schema, errors=errors
        )
