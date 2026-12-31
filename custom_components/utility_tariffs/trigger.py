"""Automation triggers for the cheapest and most expensive time of each day.

Nothing is set up first: a trigger reads the prices of the tariff the integration follows. The
day is searched from local midnight to midnight, so each trigger runs at most once a day. The
state is checked every minute, which covers new prices, a changed plan and a reload of the entry.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any, cast, override

import voluptuous as vol
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.event import async_track_time_change
from homeassistant.helpers.trigger import Trigger, TriggerActionRunner, TriggerConfig
from homeassistant.helpers.typing import ConfigType
from homeassistant.util import dt as dt_util
from utility_tariffs_lib.tariff import Window, WindowSearch, find_window

from .const import DOMAIN, SERVICE_ELECTRICITY

CONF_DURATION = "duration"
CONF_SERVICE = "service"
CONF_UTILITY = "utility"

_SCHEMA = vol.Schema({
    vol.Required("options", default=dict): {
        vol.Required(CONF_DURATION, default=timedelta(hours=1)): vol.All(
            cv.positive_time_period,
            vol.Range(min=timedelta(minutes=15), max=timedelta(hours=12)),
        ),
        vol.Required(CONF_SERVICE, default=SERVICE_ELECTRICITY): cv.string,
        vol.Optional(CONF_UTILITY): cv.string,
    }
})


def window_of_day(
    hass: HomeAssistant, options: dict[str, Any], now: datetime, *, highest: bool
) -> Window | None:
    """The cheapest (or dearest) window of today, or None while the prices are not loaded."""
    for entry in hass.config_entries.async_loaded_entries(DOMAIN):
        found = [
            coordinator
            for coordinator in entry.runtime_data.values()
            if coordinator.service == options[CONF_SERVICE]
            and options.get(CONF_UTILITY) in (None, coordinator.fuel.title)
        ]
        if len(found) != 1 or found[0].data is None:
            return None
        data = found[0].data
        zone = data.definition.timezone
        today = now.astimezone(zone).date()
        midnight = datetime.min.time()
        return find_window(data.slots, WindowSearch(
            options[CONF_DURATION], highest=highest,
            earliest_start=datetime.combine(today, midnight, zone),
            latest_end=datetime.combine(today + timedelta(days=1), midnight, zone),
        ))
    return None


class _PeriodTrigger(Trigger):
    """Runs when the window of the day starts, or ends."""

    _highest: bool
    _at_start: bool

    @classmethod
    @override
    async def async_validate_config(
        cls, hass: HomeAssistant, config: ConfigType
    ) -> ConfigType:
        return cast(ConfigType, _SCHEMA(config))

    def __init__(self, hass: HomeAssistant, config: TriggerConfig) -> None:
        super().__init__(hass, config)
        self._options = config.options or {}

    @override
    async def async_attach_runner(
        self, run_action: TriggerActionRunner, *args: object
    ) -> CALLBACK_TYPE:
        # Newer Home Assistant also passes a reporter for runs that do not happen
        def inside(now: datetime) -> tuple[bool, Window] | None:
            window = window_of_day(self._hass, self._options, now, highest=self._highest)
            return None if window is None else (window.start <= now < window.end, window)

        first = inside(dt_util.now())
        last: list[tuple[bool, Window] | None] = [first]

        @callback
        def check(now: datetime) -> None:
            found, before = inside(now), last[0]
            last[0] = found
            if found is None or before is None or found[0] == before[0]:
                return
            if found[0] != self._at_start:
                return
            # At the end, what ran is the window we were inside, not one found since
            window = found[1] if self._at_start else before[1]
            run_action(
                {
                    "start": window.start.isoformat(),
                    "end": window.end.isoformat(),
                    "price": float(window.average_price),
                },
                f"{self._describe} {'started' if self._at_start else 'ended'}",
            )

        return async_track_time_change(self._hass, check, second=0)

    @property
    def _describe(self) -> str:
        return f"the {'most expensive' if self._highest else 'cheapest'} time of the day"


class CheapestStarted(_PeriodTrigger):
    _highest, _at_start = False, True


class CheapestEnded(_PeriodTrigger):
    _highest, _at_start = False, False


class DearestStarted(_PeriodTrigger):
    _highest, _at_start = True, True


class DearestEnded(_PeriodTrigger):
    _highest, _at_start = True, False


TRIGGERS: dict[str, type[Trigger]] = {
    "cheapest_period_started": CheapestStarted,
    "cheapest_period_ended": CheapestEnded,
    "dearest_period_started": DearestStarted,
    "dearest_period_ended": DearestEnded,
}


async def async_get_triggers(hass: HomeAssistant) -> dict[str, type[Trigger]]:
    """The triggers Home Assistant offers in the automation editor."""
    return TRIGGERS
