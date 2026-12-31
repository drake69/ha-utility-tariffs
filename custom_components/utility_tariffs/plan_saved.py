"""The last comparison of plans, saved so that a restart does not lose it.

Pricing every plan of a country over a year of bills takes minutes on a small machine. Until it is
done after a restart, the dashboard and the sensors show the comparison saved here. It is given back
only for the settings it was made with, so another plan, meter or bill date never shows an old one.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from dataclasses import asdict, dataclass
from datetime import date
from typing import TYPE_CHECKING, Any

from homeassistant.helpers.storage import Store

from .const import CONF_COMPARE_BILLS, DOMAIN
from .plan_search import PlanRanking, RankedPlan

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant

_VERSION = 1

Lines = dict[str, list[dict[str, Any]]]  # each bill line and what was paid, by plan name


@dataclass(frozen=True)
class Compared:
    """The ranking and the bill lines of each range held, by its number of whole bills."""

    rankings: dict[int, PlanRanking]
    lines: dict[int, Lines]


def _mark(settings: Mapping[str, Any]) -> str:
    """Changes when a setting does. The range shown is left out: every range held is saved."""
    kept = {key: value for key, value in settings.items() if key != CONF_COMPARE_BILLS}
    text = json.dumps(kept, sort_keys=True, default=str)
    return hashlib.sha256(text.encode()).hexdigest()


def _written(ranking: PlanRanking) -> dict[str, Any]:
    days = {"first_day": ranking.first_day.isoformat(), "last_day": ranking.last_day.isoformat()}
    return {**asdict(ranking), **days}


def _read(row: dict[str, Any]) -> PlanRanking:
    return PlanRanking(**{
        **row,
        "plans": tuple(RankedPlan(**plan) for plan in row["plans"]),
        "first_day": date.fromisoformat(row["first_day"]),
        "last_day": date.fromisoformat(row["last_day"]),
    })


class SavedComparison:
    """The storage of one tariff's last comparison."""

    def __init__(self, hass: HomeAssistant, key: str) -> None:
        self._store: Store[dict[str, Any]] = Store(hass, _VERSION, f"{DOMAIN}.plan_ranking_{key}")

    async def async_save(self, settings: Mapping[str, Any], compared: Compared) -> None:
        await self._store.async_save({
            "mark": _mark(settings),
            "ranges": {
                str(count): {"ranking": _written(ranking), "lines": compared.lines.get(count, {})}
                for count, ranking in compared.rankings.items()
            },
        })

    async def async_load(self, settings: Mapping[str, Any]) -> Compared | None:
        """What was saved, or None when nothing was, or it was made with other settings."""
        saved = await self._store.async_load()
        if saved is None or saved.get("mark") != _mark(settings):
            return None
        try:
            ranges = {int(count): row for count, row in saved["ranges"].items()}
            return Compared(
                {count: _read(row["ranking"]) for count, row in ranges.items()},
                {count: row["lines"] for count, row in ranges.items()},
            )
        except (KeyError, TypeError, ValueError):  # saved by a version with other fields
            return None

    async def async_remove(self) -> None:
        await self._store.async_remove()
