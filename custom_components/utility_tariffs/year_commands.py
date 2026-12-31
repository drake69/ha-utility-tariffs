"""The websocket commands behind the "Your year ahead" card.

`utility_tariffs/year` gives the forecast of the next twelve months and, when a monthly payment is
set, where its account stands. `utility_tariffs/payment_save` keeps the payment and
`utility_tariffs/payment_remove` forgets it. Those two are for administrators only.
"""

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal
from typing import TYPE_CHECKING, Any

from utility_tariffs_lib.tariff import CostRange

from .bill_days import today_of
from .board import coordinator_for
from .const import DOMAIN
from .payment import GivenPayment, PaymentRefused, plan_on, with_payment, without_payment
from .year_ahead import DAYS_AHEAD, YearAhead, year_of

if TYPE_CHECKING:
    from homeassistant.components.websocket_api.connection import ActiveConnection
    from homeassistant.core import HomeAssistant

    from .coordinator import TariffCoordinator

WS_YEAR = f"{DOMAIN}/year"
WS_SAVE = f"{DOMAIN}/payment_save"
WS_REMOVE = f"{DOMAIN}/payment_remove"
MAX_AMOUNT = 1_000_000


def _money(amount: Decimal) -> float:
    return round(float(amount), 2)


def _range(cost: CostRange) -> dict[str, float]:
    return {"low": _money(cost.low), "likely": _money(cost.likely), "high": _money(cost.high)}


def forecast_row(year: YearAhead) -> dict[str, Any] | None:
    """The forecast and what it rests on, or None when there is none."""
    if year.cost is None or year.basis is None:
        return None
    use = year.basis.use
    change = use.change.get("import")
    return {
        **_range(year.cost),
        "from": year.today.isoformat(),
        "to": (year.today + timedelta(days=DAYS_AHEAD - 1)).isoformat(),
        "method": use.method,
        "change_percent": None if change is None else round(100 * (change - 1)),
        "repeats_prices": year.basis.repeats_prices,
    }


def account_row(year: YearAhead) -> dict[str, Any] | None:
    """Where the account of the monthly payment stands, or None with no payment or no forecast."""
    account, check = year.account, year.check
    if account is None or check is None:
        return None
    return {
        "paid": _money(check.paid),
        "spent": _money(account.costs.spent),
        "balance": _money(check.balance),
        "at_settlement": _range(check.at_settlement),
        "suggested": _money(check.suggested),
        "settling": check.settling,
        "verdict": check.verdict,
        "recorded": round(account.days_recorded / account.days, 3) if account.days else 1.0,
    }


def payment_row(coordinator: TariffCoordinator) -> dict[str, Any] | None:
    """The payment as the form shows it, or None when none is set."""
    plan = plan_on(coordinator.fuel.options, today_of(coordinator.data))
    if plan is None:
        return None
    return {
        "amount": _money(plan.instalments[-1].amount),
        "pay_day": plan.pay_day,
        "settles": plan.settles.isoformat(),
        "opened": plan.opened.isoformat(),
        "opening": _money(plan.opening),
    }


async def year_answer(coordinator: TariffCoordinator) -> dict[str, Any]:
    """Everything the card shows."""
    year = await year_of(coordinator).async_read()
    return {
        "today": today_of(coordinator.data).isoformat(),
        "reason": None if year is None else year.reason,
        "forecast": None if year is None else forecast_row(year),
        "payment": payment_row(coordinator),
        "account": None if year is None else account_row(year),
    }


def _changed(coordinator: TariffCoordinator, msg: dict[str, Any]) -> dict[str, Any]:
    options = coordinator.fuel.options
    if msg["type"] == WS_REMOVE:
        return without_payment(options)
    balance = msg.get("balance")
    given = GivenPayment(
        Decimal(str(msg["amount"])), msg["pay_day"], msg["settles"],
        None if balance is None else Decimal(str(balance)),
    )
    return with_payment(coordinator.data, options, given, today_of(coordinator.data))


async def _answer(hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]) -> None:
    coordinator = coordinator_for(hass, msg["key"])
    if coordinator is None or coordinator.accountant is None:
        connection.send_error(msg["id"], "not_found", "That tariff is not loaded")
        return
    if msg["type"] != WS_YEAR:
        try:
            options = _changed(coordinator, msg)
        except PaymentRefused as err:
            connection.send_error(msg["id"], err.key, str(err))
            return
        coordinator.fuel.async_update(hass, options)
        await year_of(coordinator).async_read()
        coordinator.async_update_listeners()
    connection.send_result(msg["id"], await year_answer(coordinator))


def register_commands(hass: HomeAssistant) -> None:
    """Add the websocket commands the card asks."""
    import voluptuous as vol  # noqa: PLC0415
    from homeassistant.components import websocket_api  # noqa: PLC0415
    from homeassistant.components.websocket_api.decorators import (  # noqa: PLC0415
        async_response,
        require_admin,
        websocket_command,
    )
    from homeassistant.helpers import config_validation as cv  # noqa: PLC0415

    def command(kind: str, fields: dict[Any, Any]) -> Any:
        schema = {vol.Required("type"): kind, vol.Required("key"): str, **fields}
        return websocket_command(schema)(async_response(_answer))

    number = vol.Any(int, float)
    payment: dict[Any, Any] = {
        vol.Required("amount"): vol.All(
            number, vol.Range(min=0, min_included=False, max=MAX_AMOUNT)
        ),
        vol.Required("pay_day"): vol.All(int, vol.Range(min=1, max=31)),
        vol.Required("settles"): cv.date,
        vol.Optional("balance"): vol.All(number, vol.Range(min=-MAX_AMOUNT, max=MAX_AMOUNT)),
    }
    websocket_api.async_register_command(hass, command(WS_YEAR, {}))
    websocket_api.async_register_command(hass, require_admin(command(WS_SAVE, payment)))
    websocket_api.async_register_command(hass, require_admin(command(WS_REMOVE, {})))
