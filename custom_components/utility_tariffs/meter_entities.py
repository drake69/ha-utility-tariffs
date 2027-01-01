"""The sensors a meter reads: one, or several added together.

A home can have more than one set of solar panels, each with its own meter, so the solar meters
are a list. Every other meter is one sensor. The accountant reads each sensor on its own, under
a reading key of its own, and books what each counted into the series of its option, where the
figures add up.

Pure Python: no Home Assistant import.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

_MORE = "#"  # joins an option key and the place of a further sensor in a reading key


def sensors_of(value: Any) -> list[str]:
    """The sensors an option holds, none when it is empty.

    Args:
        value: what the option holds: a sensor or statistic id, a list of them, or None.
    """
    if not value:
        return []
    return [value] if isinstance(value, str) else [str(one) for one in value if one]


def reading_keys(options: Mapping[str, Any], keys: Iterable[str]) -> dict[str, str]:
    """Each sensor to read, by a key of its own. The first of an option keeps the option's key.

    Args:
        options: the fuel's options.
        keys: the option keys to look at, in order.
    """
    found: dict[str, str] = {}
    for key in keys:
        for place, sensor in enumerate(sensors_of(options.get(key))):
            found[key if place == 0 else f"{key}{_MORE}{place + 1}"] = sensor
    return found


def option_of(reading_key: str) -> str:
    """The option a reading key belongs to.

    Args:
        reading_key: a key from `reading_keys`.
    """
    return reading_key.split(_MORE, 1)[0]

