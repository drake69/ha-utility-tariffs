"""What the bundled dashboard shows that no entity holds, read once for each tariff added.

The card in `frontend/utility-tariffs-dashboard.js` asks for this over two websocket commands.
`utility_tariffs/board` gives the plans compared over each range held, every whole bill line by
line, and how this bill splits between what was paid, what selling paid and what the home's own
energy saved, and the devices the picture of the home draws. `utility_tariffs/board_days` gives the
days of one earlier bill, when it is opened.
Everything else on the dashboard comes from the entities and from `utility_tariffs/tiles`.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import TYPE_CHECKING, Any

from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util

from .bill_days import DayCache
from .bill_ends import asks_for, bounds_on, saved_ends
from .bill_lines import line_amounts, pieces_of
from .bill_period import dates_mark
from .budget import budget_row
from .const import (
    CONF_COMPARE_BILLS,
    CONF_IMPORT_ENERGY,
    DOMAIN,
    METER_TARGETS,
    SERVICE_ELECTRICITY,
)
from .device_looks import pictured
from .live_power import live_power
from .meter_candidates import candidates
from .past_bills import SOLD, Home, day_rows, kinds_of, past_bill_days, past_bills, sold_in
from .plan_search import summary
from .priced import projection_now, projection_without_now, revised_bill_now, saving_now
from .projection import Projection
from .slot_length import half_hours_of
from .tile import METERS

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant

    from .coordinator import TariffCoordinator, TariffData
    from .plan_ranker import PlanRanker

WS_BOARD = f"{DOMAIN}/board"
WS_DAYS = f"{DOMAIN}/board_days"


@dataclass
class BillBook:
    """The earlier bills of one tariff, priced again only when the tariff or the history changes."""

    mark: tuple[Any, ...] = ()
    data: TariffData | None = None  # held, so that its identity cannot be another's
    bills: list[dict[str, Any]] = field(default_factory=list)
    days: dict[date, list[dict[str, Any]]] = field(default_factory=dict)
    today: DayCache = field(default_factory=DayCache)  # the days of the bill so far
    week: DayCache = field(default_factory=DayCache)  # the last seven days

    def read(self, home: Home) -> None:
        """Price the bills again if anything behind them moved."""
        now = dt_util.now()
        zone = home.data.definition.timezone
        today = now.astimezone(zone).date()
        held = home.history.between(date.min, date.max)
        before = [day for day in held if day.day < today]
        mark = (
            today,
            dates_mark(home.options),
            len(before),
            *(sum(day.total(name) for day in before) for name in ("import", "export", "house")),
        )
        if home.data is self.data and mark == self.mark:
            return
        self.bills = past_bills(home, now)
        self.days = {}
        self.data, self.mark = home.data, mark

    def days_of(self, home: Home, end: date) -> list[dict[str, Any]]:
        self.read(home)
        if end not in self.days:
            self.days[end] = past_bill_days(home, dt_util.now(), end)
        return self.days[end]


def home_of(coordinator: TariffCoordinator) -> Home | None:
    accountant, fuel = coordinator.accountant, coordinator.fuel
    if accountant is None:
        return None
    return Home(accountant.store.history, coordinator.data, fuel.options, fuel.title)


def _comparison(hass: HomeAssistant, coordinator: TariffCoordinator) -> dict[str, Any] | None:
    """The plans compared over each range held, and the range chosen."""
    ranker = coordinator.ranker
    if ranker is None or ranker.compared is None:
        return None
    return {
        "over": ranker.compared_over,
        "longest": max(ranker.rankings),
        "months": ranker.months,
        "year": ranker.bills_in_year,
        "select": er.async_get(hass).async_get_entity_id(
            "select", DOMAIN, f"{coordinator.fuel.key}_{CONF_COMPARE_BILLS}"
        ),
        "ranges": [_range(coordinator, ranker, count) for count in sorted(ranker.rankings)],
    }


def _range(coordinator: TariffCoordinator, ranker: PlanRanker, count: int) -> dict[str, Any]:
    ranking = ranker.rankings[count]
    return {
        "bills": count,
        "rank": ranking.current_rank,
        "compared": ranking.compared,
        "cheapest": ranking.cheapest or None,
        "saving": ranking.saving,
        "worth_suggesting": ranking.worth_suggesting,
        "first": ranking.first_day.isoformat(),
        "last": ranking.last_day.isoformat(),
        "summary": summary(ranking, coordinator.labels) if ranking.twelve_months else None,
        "plans": [
            {"rank": p.rank, "name": p.name, "bill": round(p.bill, 2), "yours": p.yours}
            for p in ranking.plans
        ],
        "lines": ranker.range_lines.get(count, {}),
    }


def _sold_ahead(ahead: Projection | None) -> float | None:
    """What selling is heading to pay in the days left, as a positive amount."""
    if ahead is None:
        return None
    return -float(sum(v for k, v in ahead.lines.items() if ahead.kinds.get(k) == SOLD))


def _this_bill(coordinator: TariffCoordinator, home: Home, book: BillBook) -> dict[str, Any] | None:
    """The days of the bill so far, and what selling and the home's own energy are heading for."""
    bill = revised_bill_now(coordinator)
    if bill is None:
        return None
    days = day_rows(home, bill, book.today)
    ahead = _sold_ahead(projection_now(coordinator))
    lines = {name: float(amount) for name, amount in line_amounts(pieces_of(bill)).items()}
    sold = sold_in(lines, kinds_of(pieces_of(bill)))
    return {
        "days": days,
        "waiting": half_hours_of(bill.unpriced),
        "sold": round(sold, 2),
        "sold_heading": None if ahead is None else round(sold + ahead, 2),
        "without_heading": _without_heading(coordinator),
    }


def _without_heading(coordinator: TariffCoordinator) -> float | None:
    """What this bill would be heading for with every kWh the home used bought from the grid."""
    saving, ahead = saving_now(coordinator), projection_without_now(coordinator)
    if saving is None or ahead is None:
        return None
    return round(float(saving.without_system.total + ahead.total), 2)


def _unset(hass: HomeAssistant, coordinator: TariffCoordinator) -> list[dict[str, Any]]:
    """Each meter not chosen yet, with the sensors that may fit it."""
    options = coordinator.fuel.options
    if coordinator.service != SERVICE_ELECTRICITY or not options.get(CONF_IMPORT_ENERGY):
        return []
    accountant = coordinator.accountant
    read = {option for option in METER_TARGETS if accountant and accountant.meters_of(option)}
    chosen = {options[option] for option in METER_TARGETS if options.get(option)}
    return [
        {"meter": name, "candidates": candidates(hass, option, chosen)}
        for name, option in METERS.items()
        if option != CONF_IMPORT_ENERGY and not options.get(option) and option not in read
    ]


def _dates(home: Home, book: BillBook) -> dict[str, Any]:
    """Where the bill that is running is estimated to end, and the bill to ask about."""
    today = dt_util.now().astimezone(home.data.definition.timezone).date()
    first, last = bounds_on(home.data, home.options, today)
    ends = [date.fromisoformat(bill["end"]) for bill in book.bills]
    asked = asks_for(home.options, ends)
    return {
        "start": first.isoformat(),
        "end": last.isoformat(),
        "confirmed": last in saved_ends(home.options),
        "today": today.isoformat(),
        "ask": None if asked is None else asked.isoformat(),
    }


async def board_of(
    hass: HomeAssistant, coordinator: TariffCoordinator, book: BillBook
) -> dict[str, Any]:
    """Everything the dashboard shows for one tariff that it cannot read from an entity."""
    home = home_of(coordinator)
    if home is not None:
        await hass.async_add_executor_job(book.read, home)
    return {
        "key": coordinator.fuel.key,
        "comparison": _comparison(hass, coordinator),
        "comparing": coordinator.ranker is not None and coordinator.ranker.comparing,
        "bills": book.bills if home else [],
        "dates": _dates(home, book) if home else None,
        "this_bill": _this_bill(coordinator, home, book) if home else None,
        "budget": budget_row(coordinator) if home else None,
        "unset": _unset(hass, coordinator),
        "drawn": await pictured(hass) if coordinator.service == SERVICE_ELECTRICITY else [],
        "power_sensors": await live_power(hass, coordinator),
    }


def coordinator_for(hass: HomeAssistant, key: str) -> TariffCoordinator | None:
    """The loaded tariff with the key its tile names."""
    for entry in hass.config_entries.async_loaded_entries(DOMAIN):
        for coordinator in entry.runtime_data.values():
            if coordinator.fuel.key == key and coordinator.data is not None:
                found: TariffCoordinator = coordinator
                return found
    return None


def register_commands(hass: HomeAssistant) -> None:
    """Add the websocket commands the card asks."""
    import voluptuous as vol  # noqa: PLC0415
    from homeassistant.components import websocket_api  # noqa: PLC0415
    from homeassistant.components.websocket_api.connection import (  # noqa: PLC0415
        ActiveConnection,
    )
    from homeassistant.components.websocket_api.decorators import (  # noqa: PLC0415
        async_response,
        websocket_command,
    )
    from homeassistant.helpers import config_validation as cv  # noqa: PLC0415

    board: dict[Any, Any] = {vol.Required("type"): WS_BOARD, vol.Required("key"): str}
    days: dict[Any, Any] = {
        vol.Required("type"): WS_DAYS, vol.Required("key"): str, vol.Required("end"): cv.date,
    }

    @websocket_command(board)
    @async_response
    async def ws_board(
        hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]
    ) -> None:
        coordinator = coordinator_for(hass, msg["key"])
        if coordinator is None:
            connection.send_error(msg["id"], "not_found", "That tariff is not loaded")
            return
        book = coordinator.held("bill_book", BillBook)
        connection.send_result(msg["id"], await board_of(hass, coordinator, book))

    @websocket_command(days)
    @async_response
    async def ws_days(
        hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]
    ) -> None:
        coordinator = coordinator_for(hass, msg["key"])
        home = None if coordinator is None else home_of(coordinator)
        if coordinator is None or home is None:
            connection.send_error(msg["id"], "not_found", "That tariff is not loaded")
            return
        book = coordinator.held("bill_book", BillBook)
        found = await hass.async_add_executor_job(book.days_of, home, msg["end"])
        connection.send_result(msg["id"], {"days": found})

    websocket_api.async_register_command(hass, ws_board)
    websocket_api.async_register_command(hass, ws_days)
