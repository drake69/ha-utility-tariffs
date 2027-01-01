"""The form fields for the energy meters, the bill dates and the battery, shared by the pages."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import voluptuous as vol
from homeassistant.helpers.selector import (
    DateSelector,
    EntitySelector,
    EntitySelectorConfig,
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
    StatisticSelector,
)
from homeassistant.util import dt as dt_util
from utility_tariffs_lib.tariffstore.schema import CONDITIONS

from .const import (
    BILL_MONTHS,
    CONF_BATTERY_CAPACITY,
    CONF_BATTERY_CHARGE_ENERGY,
    CONF_BATTERY_DISCHARGE_ENERGY,
    CONF_BATTERY_SOC,
    CONF_BATTERY_WEAR,
    CONF_BILL_DAYS,
    CONF_BILL_FROM,
    CONF_BILL_MONTHS,
    CONF_BILL_START_DAY,
    CONF_BILL_START_MONTH,
    CONF_CONDITIONS,
    CONF_CONNECTED_LOAD,
    CONF_CONTRACT_ENDS_ON,
    CONF_CONTRACT_REMINDER_DAYS,
    CONF_EXPORT_ENERGY,
    CONF_GAS_FROM,
    CONF_HEATING_VALUE,
    CONF_HISTORY_START,
    CONF_HOUSE_ENERGY,
    CONF_IMPORT_ENERGY,
    CONF_KWH_PER_M3,
    CONF_MAX_METER_KW,
    CONF_PRESSURE_FACTOR,
    CONF_SIGNED_UP_ON,
    CONF_SOLAR_ENERGY,
    CONF_TYPICAL_AMOUNT,
    CONF_TYPICAL_PER,
    DEFAULT_TYPICAL_PER,
    MAX_BILL_DAYS,
    MAX_BILL_START_DAY,
    MAX_REMINDER_DAYS,
    MIN_BILL_DAYS,
    ONE_METER_SERVICES,
    SERVICE_GAS,
    SERVICE_HEATING,
    SERVICE_WATER,
    TYPICAL_PER,
)
from .gas_energy import figure_error, typed_figure, with_figure
from .history_meter import HISTORY_FIELDS, is_history, join_history
from .units import GAS_VOLUME_UNITS, meter_factor

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant

_METERS = (
    CONF_IMPORT_ENERGY,
    CONF_EXPORT_ENERGY,
    CONF_HOUSE_ENERGY,
    CONF_SOLAR_ENERGY,
    CONF_BATTERY_DISCHARGE_ENERGY,
    CONF_BATTERY_CHARGE_ENERGY,
)
_NUMBERS = {
    CONF_BATTERY_CAPACITY: "kWh",
    CONF_BATTERY_WEAR: None,
    CONF_CONNECTED_LOAD: "kW",
    CONF_MAX_METER_KW: "kW",
}


# What the meter of a one-meter service is, and what a typical use of it is counted in.
_ONE_METER: dict[str, tuple[str | list[str], str]] = {
    SERVICE_GAS: (["energy", "gas"], "kWh"),
    SERVICE_WATER: ("water", "m\u00b3"),
    SERVICE_HEATING: ("energy", "kWh"),
}


def _gas_figure_fields(options: Any, *, dated: bool) -> dict[Any, Any]:
    """The energy in a cubic metre of gas, as one figure or as a bill's heating value and factor.

    With *dated* it also asks the day they start, for a meter that already has a history."""

    def suggest(key: str, value: Any) -> Any:
        return vol.Optional(key, description={"suggested_value": value})

    def number(unit: str | None = None) -> NumberSelector:
        config = NumberSelectorConfig(min=0, step="any", mode=NumberSelectorMode.BOX)
        if unit:
            config["unit_of_measurement"] = unit
        return NumberSelector(config)

    heating, pressure = (
        typed_figure(options, key) for key in (CONF_HEATING_VALUE, CONF_PRESSURE_FACTOR)
    )
    fields: dict[Any, Any] = {
        suggest(CONF_KWH_PER_M3, options.get(CONF_KWH_PER_M3)): number("kWh/m\u00b3"),
        suggest(CONF_HEATING_VALUE, heating): number("MJ/m\u00b3"),
        suggest(CONF_PRESSURE_FACTOR, pressure): number(),
    }
    if dated:
        fields[suggest(CONF_GAS_FROM, options.get(CONF_GAS_FROM))] = DateSelector()
    return fields


def _one_meter_fields(
    options: Any, service: str, priced: str = "kWh", *, dated: bool = False
) -> dict[Any, Any]:
    """Gas, water and heating have one meter, what the home used, and no battery."""
    device_class, unit = _ONE_METER[service]
    if service == SERVICE_GAS and priced == "m3":  # own rates per m3: the meter is read as it is
        device_class, unit = "gas", "m\u00b3"
    meter = EntitySelector(EntitySelectorConfig(domain="sensor", device_class=device_class))
    conversion: dict[Any, Any] = {}
    if service == SERVICE_GAS and priced == "kWh":
        conversion = _gas_figure_fields(options, dated=dated)
    return {
        vol.Optional(CONF_IMPORT_ENERGY, description=_sensor_set(options, CONF_IMPORT_ENERGY)): (
            meter
        ),
        **_history_fields(options, CONF_IMPORT_ENERGY),
        **conversion,
        vol.Optional(
            CONF_HISTORY_START, description={"suggested_value": options.get(CONF_HISTORY_START)}
        ): DateSelector(),
        **typical_fields(options, unit),
    }


def _sensor_set(options: Any, key: str) -> dict[str, Any]:
    """The sensor a meter is set to. A meter that is only a statistic has a box of its own."""
    meter = options.get(key)
    return {"suggested_value": None if is_history(meter) else meter}


def _history_fields(options: Any, *meters: str) -> dict[Any, Any]:
    """A box for the statistic of each meter that may have no sensor."""
    fields: dict[Any, Any] = {}
    for meter in meters:
        field, saved = HISTORY_FIELDS[meter], options.get(meter)
        chosen = options.get(field) or (saved if is_history(saved) else None)
        fields[vol.Optional(field, description={"suggested_value": chosen})] = StatisticSelector()
    return fields


def gas_meter_errors(
    hass: HomeAssistant, user_input: dict[str, Any], priced: str
) -> dict[str, str]:
    """Why the gas meter chosen cannot be read as what a price is for, or nothing."""
    if priced == "kWh" and (wrong := figure_error(user_input, dt_util.now().date())):
        return {"base": wrong}
    entity = user_input.get(CONF_IMPORT_ENERGY)
    state = hass.states.get(entity) if entity else None
    if state is None:  # none chosen, or one with no state yet, which is trusted
        return {}
    measured = state.attributes.get("unit_of_measurement")
    if priced == "m3":
        return {} if meter_factor(priced, measured) else {"base": "gas_needs_volume"}
    given = user_input.get(CONF_KWH_PER_M3) or user_input.get(CONF_HEATING_VALUE)
    if measured in GAS_VOLUME_UNITS and not given:
        return {"base": "gas_needs_factor"}
    return {}


def typical_fields(options: Any, unit: str) -> dict[Any, Any]:
    """What the home typically uses, for an estimated bill where there is no meter."""
    amount = NumberSelectorConfig(
        min=0, step="any", mode=NumberSelectorMode.BOX, unit_of_measurement=unit
    )
    return {
        vol.Optional(
            CONF_TYPICAL_AMOUNT,
            description={"suggested_value": options.get(CONF_TYPICAL_AMOUNT)},
        ): NumberSelector(amount),
        vol.Required(
            CONF_TYPICAL_PER, default=options.get(CONF_TYPICAL_PER, DEFAULT_TYPICAL_PER)
        ): SelectSelector(
            SelectSelectorConfig(options=list(TYPICAL_PER), translation_key="typical_per")
        ),
    }


def saved_typical(user_input: dict[str, Any]) -> dict[str, Any]:
    """The typical use that was filled in. Zero is a use, an empty box is not."""
    if user_input.get(CONF_TYPICAL_AMOUNT) is None:
        return {}
    return {
        CONF_TYPICAL_AMOUNT: float(user_input[CONF_TYPICAL_AMOUNT]),
        CONF_TYPICAL_PER: user_input.get(CONF_TYPICAL_PER, DEFAULT_TYPICAL_PER),
    }


def _meter_fields(options: Any) -> dict[Any, Any]:
    """The energy meters and the battery charge, each with its current value suggested."""
    meter = EntitySelector(EntitySelectorConfig(domain="sensor", device_class="energy"))
    charge = EntitySelector(EntitySelectorConfig(domain="sensor", device_class="battery"))
    fields: dict[Any, Any] = {
        vol.Optional(key, description=_sensor_set(options, key)): meter for key in _METERS
    }
    fields.update(_history_fields(options, *HISTORY_FIELDS))
    fields[
        vol.Optional(
            CONF_HISTORY_START, description={"suggested_value": options.get(CONF_HISTORY_START)}
        )
    ] = DateSelector()
    fields[
        vol.Optional(
            CONF_BATTERY_SOC, description={"suggested_value": options.get(CONF_BATTERY_SOC)}
        )
    ] = charge
    return fields


def _bill_fields(options: Any) -> dict[Any, Any]:
    """Where a bill starts and how long it runs. Left empty, the tariff's own dates apply."""
    day = NumberSelectorConfig(
        min=1, max=MAX_BILL_START_DAY, step=1, mode=NumberSelectorMode.BOX
    )
    month = NumberSelectorConfig(min=1, max=12, step=1, mode=NumberSelectorMode.BOX)
    lengths = [SelectOptionDict(value=str(n), label=str(n)) for n in BILL_MONTHS]
    suggested = options.get(CONF_BILL_MONTHS)
    return {
        vol.Optional(
            CONF_BILL_START_DAY, description={"suggested_value": options.get(CONF_BILL_START_DAY)}
        ): NumberSelector(day),
        vol.Optional(
            CONF_BILL_MONTHS,
            description={"suggested_value": None if suggested is None else str(suggested)},
        ): SelectSelector(SelectSelectorConfig(options=lengths)),
        vol.Optional(
            CONF_BILL_START_MONTH,
            description={"suggested_value": options.get(CONF_BILL_START_MONTH)},
        ): NumberSelector(month),
        vol.Optional(
            CONF_SIGNED_UP_ON, description={"suggested_value": options.get(CONF_SIGNED_UP_ON)}
        ): DateSelector(),
        vol.Optional(
            CONF_CONDITIONS, description={"suggested_value": options.get(CONF_CONDITIONS)}
        ): SelectSelector(
            SelectSelectorConfig(
                options=list(CONDITIONS), multiple=True, translation_key="condition",
                mode=SelectSelectorMode.DROPDOWN,
            )
        ),
        **_contract_fields(options),
    }


def _contract_fields(options: Any) -> dict[Any, Any]:
    """When the household's contract ends, and how many days before it to be reminded."""
    days = NumberSelectorConfig(min=1, max=MAX_REMINDER_DAYS, step=1, mode=NumberSelectorMode.BOX)
    return {
        vol.Optional(
            CONF_CONTRACT_ENDS_ON,
            description={"suggested_value": options.get(CONF_CONTRACT_ENDS_ON)},
        ): DateSelector(),
        vol.Optional(
            CONF_CONTRACT_REMINDER_DAYS,
            description={"suggested_value": options.get(CONF_CONTRACT_REMINDER_DAYS)},
        ): NumberSelector(days),
    }


def _day_count_fields(options: Any) -> dict[Any, Any]:
    """For a supplier that bills every so many days: how many, and a day one bill started."""
    days = NumberSelectorConfig(
        min=MIN_BILL_DAYS, max=MAX_BILL_DAYS, step=1, mode=NumberSelectorMode.BOX
    )
    return {
        vol.Optional(
            CONF_BILL_DAYS, description={"suggested_value": options.get(CONF_BILL_DAYS)}
        ): NumberSelector(days),
        vol.Optional(
            CONF_BILL_FROM, description={"suggested_value": options.get(CONF_BILL_FROM)}
        ): DateSelector(),
    }


def setup_fields(values: dict[str, Any], service: str, priced: str) -> dict[Any, Any]:
    """The meters and the bill dates of a new tariff, on one page."""
    one = service in ONE_METER_SERVICES
    meters = _one_meter_fields(values, service, priced) if one else _meter_fields(values)
    return {**meters, **_bill_fields(values)}


async def setup_meters(
    hass: HomeAssistant, typed: dict[str, Any], service: str, priced: str
) -> tuple[dict[str, Any], dict[str, str]]:
    """The answers of that page as they are saved, or as they were typed and what is wrong."""
    joined, errors = await join_history(hass, typed, service, priced)
    if service == SERVICE_GAS and not errors:
        errors = gas_meter_errors(hass, joined, priced)
    return joined, errors


def _saved_setup(user_input: dict[str, Any]) -> dict[str, Any]:
    """The meters, battery charge and bill dates that were filled in."""
    data: dict[str, Any] = {}
    meters = (*_METERS, CONF_BATTERY_SOC, CONF_HISTORY_START, CONF_SIGNED_UP_ON)
    data.update({k: user_input[k] for k in meters if user_input.get(k)})
    figures = with_figure({}, user_input, dt_util.now().date())
    data.update({key: value for key, value in figures.items() if value})
    bills = (CONF_BILL_START_DAY, CONF_BILL_MONTHS, CONF_BILL_START_MONTH)
    data.update({k: int(user_input[k]) for k in bills if user_input.get(k)})
    if user_input.get(CONF_CONTRACT_ENDS_ON):
        data[CONF_CONTRACT_ENDS_ON] = user_input[CONF_CONTRACT_ENDS_ON]
        if days := user_input.get(CONF_CONTRACT_REMINDER_DAYS):
            data[CONF_CONTRACT_REMINDER_DAYS] = int(days)
    if user_input.get(CONF_CONDITIONS):
        data[CONF_CONDITIONS] = list(user_input[CONF_CONDITIONS])
    return data | saved_typical(user_input)
