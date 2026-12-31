"""How finely the use of a home is kept: by the half hour, or by the quarter hour.

Most plans are priced exactly from half hours. A plan on a price that changes every quarter hour is
billed on the use of each one, so its use is kept that way. The library says which a plan needs.
"""

from __future__ import annotations

from datetime import timedelta
from typing import TYPE_CHECKING

from utility_tariffs_lib.tariff import has_peak_charge, slot_seconds_for
from utility_tariffs_lib.tariff.defaults import SLOT_SECONDS

if TYPE_CHECKING:
    from collections.abc import Iterable
    from datetime import datetime

    from .coordinator import TariffData


def use_slot_seconds(data: TariffData) -> int:
    """The length of the slots new use is kept in, the shorter one a pair of plans needs.

    A plan that charges for the highest peak stays at half hours, which its peak is worked out from.
    """
    plans = [(data.definition, data.series)]
    if data.pair is not None:
        plans.append((data.pair.definition, data.series))
    if any(has_peak_charge(definition) for definition, _series in plans):
        return SLOT_SECONDS
    return min(slot_seconds_for(definition, series) for definition, series in plans)


def half_hours_of(starts: Iterable[datetime]) -> int:
    """How many half hours hold *starts*, the slots of a bill that wait for a price."""
    return len({start - timedelta(minutes=start.minute % 30) for start in starts})
