"""What a home's water, gas or oil went on in the last days, read from Home Assistant.

This gathers what `use_advice` works from: the meter's half hours with their prices, when the
boiler was on, what a tank held, and the water devices of the Energy dashboard's own list. The
page asks for it over `utility_tariffs/uses`.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone, tzinfo
from functools import partial
from statistics import median
from typing import TYPE_CHECKING, Any, Literal

from homeassistant.components.recorder.history import get_significant_states
from homeassistant.components.recorder.statistics import statistics_during_period
from homeassistant.core import State
from homeassistant.helpers.recorder import get_instance
from homeassistant.util import dt as dt_util
from homeassistant.util.unit_conversion import TemperatureConverter, VolumeConverter
from utility_tariffs_lib.tariff.slots import local_midnight

from .board import home_of
from .const import CONF_IMPORT_ENERGY, SERVICE_ELECTRICITY
from .device_advice import Tip
from .device_book import RUN_DAYS, levels_of
from .device_costs import apart
from .device_diary import prices_ahead
from .device_groups import Grouping
from .device_prices import DayPricer
from .device_types import guess, plain
from .history_meter import is_history
from .past_bills import Home
from .units import shown_unit
from .use_advice import (
    HALF_HOUR,
    Part,
    Slot,
    Spans,
    against_weather,
    cheaper_heat,
    draws,
    falls_unburned,
    joined,
    lower_flow,
    never_stops,
    outlook,
    shared,
)
from .use_setup import (
    FLOW,
    HEATING,
    HOT_WATER,
    OUTSIDE,
    TANK,
    TANK_USE,
    WATER_USE,
    Setup,
    SetupStore,
    use_of,
)

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant

    from .coordinator import TariffCoordinator

_WEATHER_DAYS = 70
_LITRES = 1000.0
_FIRING = 40.0  # °C. Water cooler than this stands in the pipes
_MOST_LITRES = 2000.0  # in five minutes: more is a meter that was changed or reset
# The heat in one unit of a fuel, in kWh: a litre of heating oil, a kilogram of LPG.
_HEAT = {"kWh": 1.0, "l": 10.0, "kg": 12.8}
_ICONS = (
    ("mdi:shower-head", "shower|dusche|douche|ducha|doccia|prysznic|chuveiro|brus|cithfholc"),
    ("mdi:toilet", "toilet|wc |toilette|inodoro|toaleta|sanita|leithreas"),
    ("mdi:bathtub", "bath|badewanne|baignoire|banera|vasca|wanna|banheira|badekar|folcad"),
    ("mdi:sprinkler-variant", "garden|sprinkler|irrigat|hose|garten|jardin|giardino|tuin|ogrod"
                              "|have|gairdin|rega "),
    ("mdi:faucet", "tap|sink|kitchen|wasserhahn|robinet|grifo|rubinetto|kraan|kran|torneira|vask"),
)
_KINDS = {"washer": "mdi:washing-machine", "dish": "mdi:dishwasher", "water": "mdi:water-boiler",
          "pool": "mdi:pool", "tub": "mdi:hot-tub"}


@dataclass(frozen=True)
class Asked:
    """One tariff, with what was chosen for it and the days looked at."""

    coordinator: TariffCoordinator
    use: str
    setup: Setup
    now: datetime

    @property
    def hass(self) -> HomeAssistant:
        return self.coordinator.hass

    @property
    def zone(self) -> tzinfo:
        return self.coordinator.data.definition.timezone

    @property
    def unit(self) -> str:
        return self.coordinator.data.definition.unit

    @property
    def since(self) -> datetime:
        first = self.now.astimezone(self.zone).date() - timedelta(days=RUN_DAYS - 1)
        return local_midnight(first, self.zone).astimezone(timezone.utc)


async def uses_of(coordinator: TariffCoordinator) -> dict[str, Any] | None:
    """Everything the page says of what a tariff's use went on, or None where it says nothing."""
    use = use_of(coordinator)
    if use is None:
        return None
    hass, unit = coordinator.hass, coordinator.data.definition.unit
    chosen = await SetupStore(hass).of(coordinator.fuel.key)
    asked = Asked(coordinator, use, Setup(hass, chosen, use, unit), dt_util.utcnow())
    home = home_of(coordinator)
    slots = [] if home is None else await hass.async_add_executor_job(_slots, home, asked)
    found = await (_water(asked, slots) if use == WATER_USE else _burned(asked, home, slots))
    return {
        "use": use, "unit": shown_unit(unit), "days": _days(slots, asked.zone),
        "tank": None, **found, "tips": [tip.as_dict() for tip in found["tips"] if tip],
        "setup": {"now": asked.setup.now, "roles": asked.setup.roles},
    }


def _days(slots: Sequence[Slot], zone: tzinfo) -> int:
    return len({slot.start.astimezone(zone).date() for slot in slots})


def _slots(home: Home, asked: Asked) -> list[Slot]:
    """Each priced half hour of the last days. A meter read a day late says nothing by the hour."""
    if is_history(home.options.get(CONF_IMPORT_ENERGY)):
        return []
    first, today = (at.astimezone(asked.zone).date() for at in (asked.since, asked.now))
    pricer, found = DayPricer(home.history, home.data, home.options, today), []
    for day in home.history.between(first, today):
        begin = day.start.astimezone(timezone.utc)
        rows = zip(day.flows["import"], pricer.prices(day).paid, day.seconds, strict=True)
        found += [
            Slot(begin + HALF_HOUR * index, used, price)
            for index, (used, price, seconds) in enumerate(rows)
            if price is not None and seconds > 0
        ]
    return found


def _row(use: str, part: Part, **more: Any) -> dict[str, Any]:
    return {"id": use, "used": round(part.used, 3), "cost": round(part.cost, 2), **more}


# ---- Water ----


async def _water(asked: Asked, slots: Sequence[Slot]) -> dict[str, Any]:
    litres = _LITRES if asked.unit == "m3" else 1.0
    listed = await _water_devices(asked.hass)
    ids = [row["stat_consumption"] for row in listed]
    inside = {row["stat_consumption"]: row["included_in_stat"] for row in listed
              if row.get("included_in_stat")}
    read = partial(_changes, asked, ids)
    hours, steps = apart(await read("hour"), inside), apart(await read("5minute"), inside)
    prices = {slot.start: slot.price for slot in slots}
    homes, rows, known = Grouping(asked.hass), [], Part()
    for row in listed:
        device = row["stat_consumption"]
        part = Part()
        for hour, drawn in hours.get(device, {}).items():
            if hour in prices:
                part = part.plus(drawn / litres, prices[hour])
        name, times = row.get("name") or homes.of(device).name, draws(steps.get(device, {}))
        known = Part(known.used + part.used, known.cost + part.cost)
        rows.append(_row(device, part, name=name, icon=_icon(name), times=len(times), each=(
            round(sum(times) / len(times), 1) if times else None
        )))
    rows.sort(key=lambda row: -row["cost"])
    if rows and slots:
        whole = _total(slots)
        rest = Part(max(whole.used - known.used, 0.0), max(whole.cost - known.cost, 0.0))
        rows.append(_row("rest", rest))
    return {"parts": rows if slots else [], "tips": [never_stops(slots, asked.zone, litres)]}


def _total(slots: Iterable[Slot]) -> Part:
    whole = Part()
    for slot in slots:
        whole = whole.plus(slot.used, slot.price)
    return whole


async def _water_devices(hass: HomeAssistant) -> list[Mapping[str, Any]]:
    """The water devices of the Energy dashboard."""
    from homeassistant.components.energy.data import async_get_manager  # noqa: PLC0415

    saved: Mapping[str, Any] = (await async_get_manager(hass)).data or {}
    return list(saved.get("device_consumption_water", []))


def _icon(name: str) -> str:
    words = plain(name)
    for icon, parts in _ICONS:
        if any(f" {part}" in words for part in parts.split("|")):
            return icon
    return _KINDS.get(guess([name], None, set()), "mdi:water")


async def _changes(
    asked: Asked, sensors: Sequence[str], period: Literal["5minute", "hour"]
) -> dict[str, dict[datetime, float]]:
    """The litres each water device counted in each step of the statistics."""
    if not sensors or "recorder" not in asked.hass.config.components:
        return {}
    rows = await get_instance(asked.hass).async_add_executor_job(
        statistics_during_period, asked.hass, asked.since, asked.now, set(sensors), period,
        {"volume": "L"}, {"change"},
    )
    most = _MOST_LITRES * (1 if period == "5minute" else 12)
    return {
        sensor: {
            datetime.fromtimestamp(row["start"], timezone.utc): float(change)
            for row in found
            if (change := row.get("change")) is not None and 0 <= change <= most
        }
        for sensor, found in rows.items()
    }


# ---- Gas, oil and other heat ----


async def _burned(asked: Asked, home: Home | None, slots: Sequence[Slot]) -> dict[str, Any]:
    setup = asked.setup
    names = {role: entity for role in (HEATING, HOT_WATER) if (entity := setup.entity(role))}
    burning = await _on(asked, names)
    parts = shared(slots, burning) if burning and slots else {}
    tank, falls = await _tank(asked, joined(*burning.values()) if burning else None)
    warm = None if home is None else await _outside(asked)
    return {
        "parts": [_row(name, part, entity=names.get(name)) for name, part in parts.items()
                  if part.used > 0 or name in names],
        "tank": tank,
        "tips": [
            falls,
            lower_flow(await _flow(asked), tank=setup.stored),
            _cheaper(asked, slots) if setup.stored else None,
            against_weather(_by_day(home, asked), warm) if home and warm else None,
        ],
    }


async def _on(asked: Asked, names: Mapping[str, str]) -> dict[str, Spans]:
    """When the boiler was heating and when it made hot water. Empty when neither is recorded."""
    if not names or "recorder" not in asked.hass.config.components:
        return {}
    read = await get_instance(asked.hass).async_add_executor_job(partial(
        get_significant_states, asked.hass, asked.since, asked.now, list(set(names.values())),
        significant_changes_only=False,
    ))
    return {role: _spans(read.get(entity, []), asked.now) for role, entity in names.items()
            if read.get(entity)}


def _spans(states: Iterable[State | Mapping[str, Any]], now: datetime) -> Spans:
    found: list[tuple[datetime, datetime]] = []
    since: datetime | None = None
    for state in states:
        if not isinstance(state, State):
            continue
        if _is_on(state):
            since = since or state.last_updated
        elif since is not None:
            found.append((since, state.last_updated))
            since = None
    return found if since is None else [*found, (since, now)]


def _is_on(state: State) -> bool:
    # A state read from the recorder has no `domain` of its own.
    if state.entity_id.startswith("climate."):
        return state.attributes.get("hvac_action") in ("heating", "preheating")
    return state.state == "on"


async def _flow(asked: Asked) -> float | None:
    """How hot the boiler sends its water out, in the hours of the last two days it was on.

    The middle one is taken, as a boiler is hotter for the hour or so it fills a tank.
    """
    entity = asked.setup.entity(FLOW)
    if entity is None or (state := asked.hass.states.get(entity)) is None:
        return None
    span = (asked.now - timedelta(days=2), asked.now)
    read = await levels_of(asked.coordinator, [entity], span, "hour")
    celsius = _celsius(state)
    if ran := [flow for _, level in read.get(entity, []) if (flow := celsius(level)) >= _FIRING]:
        return median(ran)
    current = _number(state)
    return None if current is None else celsius(current)


def _number(state: State | None) -> float | None:
    try:
        return None if state is None else float(state.state)
    except ValueError:  # unavailable or unknown
        return None


def _celsius(state: State) -> Callable[[float], float]:
    unit = state.attributes.get("unit_of_measurement") or "°C"
    return TemperatureConverter.converter_factory(unit, "°C")


def _by_day(home: Home, asked: Asked) -> dict[date, float]:
    """What the meter counted on each whole day."""
    today = asked.now.astimezone(asked.zone).date()
    first = today - timedelta(days=_WEATHER_DAYS)
    return {
        day.day: day.total("import")
        for day in home.history.between(first, today - timedelta(days=1)) if day.coverage > 0.95  # noqa: PLR2004
    }


async def _outside(asked: Asked) -> dict[date, float]:
    """The average temperature outside on each day, in degrees Celsius."""
    entity = asked.setup.entity(OUTSIDE)
    if entity is None or (state := asked.hass.states.get(entity)) is None:
        return {}
    span = (asked.now - timedelta(days=_WEATHER_DAYS), asked.now)
    read = await levels_of(asked.coordinator, [entity], span, "hour")
    celsius, days = _celsius(state), dict[date, list[float]]()
    for at, level in read.get(entity, []):
        days.setdefault(at.astimezone(asked.zone).date(), []).append(celsius(level))
    return {day: sum(found) / len(found) for day, found in days.items()}


def _cheaper(asked: Asked, slots: Sequence[Slot]) -> Tip | None:
    """Whether the boiler or an electric heater makes hot water for less, on the plans followed."""
    heat, ahead = _HEAT.get(asked.unit), prices_ahead(asked.coordinator, asked.now)
    paid = slots[-1].price if slots else next((p.paid for p in ahead.values()), None)
    if heat is None or paid is None:
        return None
    for other in asked.coordinator.fuel.entry.runtime_data.values():
        same = other.data and other.data.definition.currency \
            == asked.coordinator.data.definition.currency
        if other.service == SERVICE_ELECTRICITY and same:
            until = asked.now + timedelta(days=1)
            prices = [price.paid for at, price in prices_ahead(other, asked.now).items()
                      if asked.now - HALF_HOUR < at < until]
            return cheaper_heat(paid / heat, min(prices, default=None))
    return None


async def _tank(asked: Asked, burning: Spans | None) -> tuple[dict[str, Any] | None, Tip | None]:
    """What the tank holds and how long it lasts, and whether it falls with the burner off."""
    entity = asked.setup.entity(TANK) if asked.use == TANK_USE else None
    state = None if entity is None else asked.hass.states.get(entity)
    if entity is None or state is None or (level := _number(state)) is None:
        return None, None
    amount_of = _amount(state, asked)
    span = (asked.now - timedelta(days=30), asked.now)
    read = [(at, amount_of(held)) for at, held in (
        await levels_of(asked.coordinator, [entity], span, "hour")
    ).get(entity, [])]
    ahead, capacity = outlook(read, asked.now, asked.zone), asked.setup.capacity
    percent = _percent(state)
    held = amount_of(level)
    amount = None if percent and capacity is None else round(held, 1)
    share = level if percent else held / capacity * 100 if capacity else None
    recent = [row for row in read if row[0] >= asked.since]
    fell = None if burning is None else falls_unburned(recent, burning, asked.since)
    return {
        "amount": amount, "percent": None if share is None else round(min(share, 100.0)),
        "a_day": round(ahead.a_day, 2) if ahead and amount is not None else None,
        "days": ahead.days if ahead else None, "order_in": ahead.order_in if ahead else None,
    }, fell if amount is not None else None


def _percent(state: State) -> bool:
    return state.attributes.get("unit_of_measurement") == "%"


def _amount(state: State, asked: Asked) -> Callable[[float], float]:
    """A reading of the tank in the tariff's unit, or in percent when its size is not known."""
    if _percent(state):
        return lambda level: level * (asked.setup.capacity or 100.0) / 100
    unit = state.attributes.get("unit_of_measurement")
    if unit in VolumeConverter.VALID_UNITS:
        return VolumeConverter.converter_factory(unit, shown_unit(asked.unit))
    return float
