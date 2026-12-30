"""Which sensors of a device are suggested, so that what it used is counted once."""

from __future__ import annotations

import pytest

from custom_components.utility_tariffs.device_groups import Reading, suggested


def _readings(prefix: str, *rows: tuple[str, float]) -> list[Reading]:
    """Sensors with ids made as Home Assistant makes them, from the device and the short name."""
    return [
        Reading(f"sensor.{prefix}_{short.lower().replace(' ', '_')}", short, kwh, False)
        for short, kwh in rows
    ]


@pytest.mark.parametrize(("device", "rows", "best"), [
    ("Dryer plug", [("Energy today", 3.0), ("Energy", 90.0), ("Energy this month", 95.0)],
     ["Energy"]),
    ("Office strip", [("Socket 1 energy", 5.0), ("Socket 2 energy", 9.0)],
     ["Socket 1 energy", "Socket 2 energy"]),
    ("Office strip", [("Socket 1 energy", 5.0), ("Socket 2 energy", 9.0), ("Total energy", 14.0)],
     ["Total energy"]),
    ("Shelly", [("Channel A energy", 5.0), ("Channel B energy", 9.0)],
     ["Channel A energy", "Channel B energy"]),
    ("Meter plug", [("Energy", 5.0), ("Energy returned", 9.0)], ["Energy"]),
    ("Heat pump", [("Heating energy", 50.0), ("Heat produced", 200.0), ("Defrost energy", 2.0)],
     ["Heating energy"]),
    # The device's own name says nothing about a sensor, even when it holds such a word.
    ("Daily session", [("Energy", 5.0), ("Energy today", 1.0)], ["Energy"]),
    # Nothing but sensors that start again: the fullest one is better than none.
    ("Old plug", [("Energy today", 1.0), ("Energy this year", 80.0)], ["Energy this year"]),
])
def test_what_a_device_used_is_suggested_once(
    device: str, rows: list[tuple[str, float]], best: list[str]
) -> None:
    readings = _readings(device.lower().replace(" ", "_"), *rows)

    found = suggested(device, readings)

    assert [reading.short for reading in readings if reading.id in found] == best


def test_a_sensor_that_says_it_starts_again_is_not_suggested() -> None:
    cycle = Reading("sensor.plug_verbrauch_heute", "Verbrauch heute", 9.0, True)
    whole = Reading("sensor.plug_verbrauch", "Verbrauch", 4.0, False)

    assert suggested("Plug", [cycle, whole]) == [whole.id]
