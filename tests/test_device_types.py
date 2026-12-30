"""What kind of device a name stands for, in the languages the dashboard has."""

from __future__ import annotations

import pytest

from custom_components.utility_tariffs.device_types import KINDS, ROLES, guess


@pytest.mark.parametrize(("name", "kind"), [
    ("Fridge Today", "fridge"), ("Zappi 1234", "charger"), ("EV", "charger"),
    ("Kühlschrank", "fridge"), ("Heat pump", "heat"), ("Heat pump dryer", "dryer"),
    ("Hot water cylinder", "water"), ("Lave-vaisselle", "dish"), ("Sèche-linge", "dryer"),
    ("Pralka", "washer"), ("Lodówka", "fridge"), ("Køleskab", "fridge"),
    ("Máquina de lavar roupa", "washer"), ("Meaisín níocháin", "washer"),
    ("Lavastoviglie", "dish"), ("Laadpaal", "charger"), ("Dehumidifier", "dry"),
    ("Storage heater", "store"), ("Swimming pool pump", "pool"), ("Hot tub", "tub"),
    ("E-bike shed", "bike"), ("Bedroom AC", "cool"), ("Oven", "cook"), ("Office lamp", "light"),
    ("Home office", "desk"), ("Living room TV", "tv"), ("Bathroom fan", "fan"),
    ("Loft PIV", "vent"), ("Lüftungsanlage", "vent"), ("Ventilator", "fan"),
    ("Home server", "net"), ("Broadband router", "net"),
    ("Level sensor", "other"), ("Forever", "other"), ("Whirlpool washing machine", "washer"),
])
def test_a_name_says_what_a_device_is(name: str, kind: str) -> None:
    assert guess([name], None, ()) == kind


def test_the_first_name_that_says_anything_wins() -> None:
    assert guess(["Socket 3", "Tumble dryer", "fridge_energy"], None, ()) == "dryer"


def test_with_no_telling_name_the_integration_and_its_entities_say_it() -> None:
    assert guess(["Garage"], "easee", {"switch"}) == "charger"
    assert guess(["Garage"], "mqtt", {"switch", "water_heater"}) == "water"
    assert guess(["Garage"], "mqtt", {"switch"}) == "other"


def test_every_kind_has_an_icon_and_shows_only_what_can_be_shown() -> None:
    for name, kind in KINDS.items():
        assert kind.icon.startswith("mdi:"), name
        assert kind.roles and set(kind.roles) <= set(ROLES), name
