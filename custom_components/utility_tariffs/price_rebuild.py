"""Rebuilds the saved price statistics after the store corrects a tariff.

The Import and Export price sensors keep long-term statistics. When the store replaces a wrong
revision, the prices those statistics hold from the correction's first day are wrong, and so is
anything priced from them, such as the Energy dashboard. This module spots the correction in the
store's index, works out the prices each hour should have had under the revision in force then,
and writes them over the old hours with the recorder's own import call. It touches only this
integration's price sensors, and only the hours from the first day affected.

A tariff priced from a published feed has its prices in the feed, not in the tariff file, so a
correction of the file changes none of its past prices and nothing is rebuilt for it.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import date, datetime
from typing import TYPE_CHECKING, Any, Literal

from homeassistant.components.recorder.models import StatisticData, StatisticMetaData
from homeassistant.components.recorder.statistics import async_import_statistics, get_metadata
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util
from utility_tariffs_lib.tariff import PriceSlot, Revision
from utility_tariffs_lib.tariffstore import StoreError

from .const import (
    CONF_AREA,
    CONF_CORRECTIONS,
    CONF_COUNTRY,
    CONF_MANUAL,
    CONF_NAME,
    CONF_PROVIDER,
    CONF_TARIFF,
    DOMAIN,
)
from .correction import DEFAULT_MODE, MODE_AUTO, MODE_NEVER, detect, snapshot
from .export_plan import export_of
from .manual import revisions_between, revisions_of
from .pair import merge_slots
from .price_history import hourly_prices
from .price_windows import timeline_over, windowed, windows_by_plan

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant

    from .coordinator import TariffCoordinator

_LOGGER = logging.getLogger(__name__)
_VERSION = 1
SEEN = ("seen", "seen_supply")  # where the checksums of each plan of the home are saved
ISSUE_CORRECTED = "tariff_corrected"
# The sensors whose statistics are prices the tariff file decides.
PRICE_SENSORS: tuple[tuple[str, Literal["import", "export"]], ...] = (
    ("import_price", "import"),
    ("export_price", "export"),
)


@dataclass(frozen=True)
class Rebuilt:
    """What a rebuild wrote, for the log and the service's answer."""

    hours: int = 0
    sensors: int = 0
    first_day: date | None = None


class PriceRebuilder:
    """Watches one tariff for a correction and rebuilds its price statistics."""

    def __init__(self, hass: HomeAssistant, coordinator: TariffCoordinator) -> None:
        self._hass = hass
        self._coordinator = coordinator
        key = coordinator.fuel.store_key
        self._store: Store[dict[str, Any]] = Store(hass, _VERSION, f"{DOMAIN}.corrections_{key}")

    @property
    def mode(self) -> str:
        value = self._coordinator.fuel.options.get(CONF_CORRECTIONS, DEFAULT_MODE)
        return str(value)

    async def async_check(self) -> None:
        """Compare the store's revisions with those seen before, and act by the chosen mode."""
        fuel = self._coordinator.fuel
        entry = fuel.data
        if CONF_MANUAL in entry:
            return
        held = await self._store.async_load() or {}
        pending = date.fromisoformat(held["pending"]) if held.get("pending") else None
        own = (entry[CONF_COUNTRY], entry[CONF_PROVIDER], entry[CONF_TARIFF], entry[CONF_AREA])
        seen: dict[str, dict[str, str]] = {}
        for name, plan in zip(SEEN, plans_followed(self._coordinator), strict=False):
            rows = await self._coordinator.access.async_revision_rows(*(plan or own)[:3])
            found = detect(held.get(name, {}), rows)
            if found is not None:
                pending = found.first_day if pending is None else min(pending, found.first_day)
            seen[name] = snapshot(rows)
        pending = await self._act(pending)
        await self._store.async_save(
            {**seen, "pending": None if pending is None else pending.isoformat()}
        )

    async def _act(self, pending: date | None) -> date | None:
        """Do what the mode says about a correction waiting. Returns what is still waiting."""
        issue = f"{ISSUE_CORRECTED}_{self._coordinator.fuel.subentry_id}"
        if pending is None or self.mode == MODE_NEVER:
            ir.async_delete_issue(self._hass, DOMAIN, issue)
            return None if self.mode == MODE_NEVER else pending
        if self.mode == MODE_AUTO:
            await self.async_rebuild(pending)
            ir.async_delete_issue(self._hass, DOMAIN, issue)
            return None
        ir.async_create_issue(
            self._hass, DOMAIN, issue, is_fixable=False, severity=ir.IssueSeverity.WARNING,
            translation_key=ISSUE_CORRECTED,
            translation_placeholders={
                "tariff": self._coordinator.fuel.title, "date": pending.isoformat(),
            },
        )
        return pending

    async def async_rebuild(self, first_day: date) -> Rebuilt:
        """Write the right price for each hour from *first_day* up to the start of this hour."""
        coordinator = self._coordinator
        data = coordinator.data
        if "recorder" not in self._hass.config.components:
            return Rebuilt()
        if data is None or data.on_a_feed:
            return Rebuilt()
        zone = data.definition.timezone
        today = dt_util.now().astimezone(zone).date()
        first_day = min(first_day, today)
        first_day = await first_priced_day(coordinator, first_day, today)
        end = dt_util.utcnow().replace(minute=0, second=0, microsecond=0)
        start = datetime.combine(first_day, datetime.min.time(), zone)
        slots = await self._slots(first_day, (start, end))
        sensors = hours = 0
        for key, flow in PRICE_SENSORS:
            written = await self._write(key, hourly_prices(slots, flow), end)
            sensors += bool(written)
            hours += written
        _LOGGER.info(
            "Rebuilt %d hours of price statistics for %s from %s", hours, coordinator.fuel.title,
            first_day,
        )
        return Rebuilt(hours, sensors, first_day)

    async def _slots(
        self, first_day: date, span: tuple[datetime, datetime]
    ) -> tuple[PriceSlot, ...]:
        """The prices of the plan over *span*, or of both plans of a pair added."""
        coordinator = self._coordinator
        found = []
        timeline = timeline_over(span, {}, coordinator.data.is_holiday)
        for plan, windows in zip(
            plans_followed(coordinator), windows_by_plan(coordinator), strict=True
        ):
            revisions = await revisions_since(coordinator, first_day, span[1].date(), plan)
            found.append(await self._hass.async_add_executor_job(
                windowed, timeline, revisions, windows
            ))
        return found[0] if len(found) == 1 else merge_slots(found[0], found[1])

    async def _write(self, key: str, prices: list[Any], end: datetime) -> int:
        """Replace the hours of one price sensor. A sensor with no history here is left alone."""
        unique = f"{self._coordinator.fuel.key}_{key}"
        entity_id = er.async_get(self._hass).async_get_entity_id("sensor", DOMAIN, unique)
        if entity_id is None:
            return 0
        meta = await _recorder_metadata(self._hass, entity_id)
        if meta is None:
            return 0
        rows = [
            StatisticData(start=p.start, mean=p.mean, min=p.low, max=p.high)
            for p in prices
            if p.start < end
        ]
        async_import_statistics(self._hass, meta, rows)
        return len(rows)


async def _recorder_metadata(hass: HomeAssistant, entity_id: str) -> StatisticMetaData | None:
    """The metadata the recorder already holds for the sensor, so an import changes rows only."""
    from functools import partial

    from homeassistant.helpers.recorder import get_instance

    found = await get_instance(hass).async_add_executor_job(
        partial(get_metadata, hass, statistic_ids={entity_id})
    )
    if entity_id not in found:
        return None
    return found[entity_id][1]


__all__ = ["ISSUE_CORRECTED", "PriceRebuilder", "Rebuilt"]

type PlanKeys = tuple[str, str, str, str]  # country, provider, tariff, area


def plans_followed(coordinator: TariffCoordinator) -> list[PlanKeys | None]:
    """What `revisions_since` reads for each plan the home is billed on: None for the followed
    plan, and the keys of the supply plan of a pair."""
    supply = coordinator.reader.supply_keys()
    return [None] if supply is None else [None, supply]


async def first_priced_day(coordinator: TariffCoordinator, first: date, today: date) -> date:
    """*first*, or the first day the plan, or both plans of a pair, have prices when that is later.

    A history can reach back before the store holds the plan, and the days before it have
    no price. They are left out, so the days that can be priced still are.
    """
    entry = coordinator.fuel.data
    if CONF_MANUAL in entry:
        return first
    own = (entry[CONF_COUNTRY], entry[CONF_PROVIDER], entry[CONF_TARIFF], entry[CONF_AREA])
    for plan in plans_followed(coordinator):
        first = max(first, await _begins(coordinator, plan or own, first, today))
    return first


async def _begins(
    coordinator: TariffCoordinator, plan: PlanKeys, first: date, today: date
) -> date:
    where, area = plan[:3], plan[3]
    try:
        await coordinator.access.async_definition(*where, first, area=area)
    except StoreError:
        starts = await coordinator.access.async_revision_starts(*where, first, today)
        return starts[0][0] if starts else first
    return first


async def revisions_since(
    coordinator: TariffCoordinator, first_day: date, today: date,
    plan: tuple[str, str, str, str] | None = None,
) -> list[Revision]:
    """The definition in force on *first_day* and each one that started after it. The plan is
    the followed one, or the one *plan* names (country, provider, tariff, area)."""
    entry = coordinator.fuel.data
    if CONF_MANUAL in entry:
        everything = revisions_of(entry, entry[CONF_NAME], coordinator.hass.config.currency)
        return revisions_between(everything, first_day, today)
    access = coordinator.access
    country, provider, tariff, area = plan or (
        entry[CONF_COUNTRY], entry[CONF_PROVIDER], entry[CONF_TARIFF], entry[CONF_AREA]
    )
    where = (country, provider, tariff)
    export = None if plan else export_of(entry)
    starts = await access.async_revision_starts(*where, first_day, today)
    return [
        Revision(day, await access.async_definition(*where, day, area=area, export=export))
        for day in (first_day, *(day for day, _number in starts))
    ]
