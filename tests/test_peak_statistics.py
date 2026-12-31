"""The meter's own peak of earlier months, read from the long-term statistics of its sensor."""

from __future__ import annotations

from collections.abc import Callable
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.components.recorder.models import (
    StatisticData,
    StatisticMeanType,
    StatisticMetaData,
)
from homeassistant.components.recorder.statistics import async_import_statistics
from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.components.recorder.common import (
    async_wait_recording_done,
)
from utility_tariffs_lib.tariffstore import folder_reader

from custom_components.utility_tariffs.const import CONF_IMPORT_ENERGY, CONF_PEAK_METER
from tests.support.fuel import DATA, NOON, coordinator_of, setup_fuel
from tests.support.meters import METER, set_meter
from tests.support.peaks import average_peak_store

METER_PEAK = "sensor.meter_peak"


@pytest.fixture(autouse=True)
def _enable_custom_integrations(recorder_mock: object, enable_custom_integrations: None) -> None:
    """Start the recorder before `hass`."""


async def test_earlier_months_come_from_the_statistics(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, use_store: Callable[..., Path],
    tmp_path: Path,
) -> None:
    freezer.move_to(NOON)
    use_store(folder_reader(average_peak_store(tmp_path / "peak")))
    set_meter(hass, METER, 100.0)
    october = datetime(2026, 9, 30, 23, tzinfo=timezone.utc)  # midnight in Dublin
    november = datetime(2026, 11, 1, tzinfo=timezone.utc)
    kw = {
        october: 9.0,  # September's, still shown in the first hour
        october + timedelta(hours=1): 0.5,
        october + timedelta(days=20): 5.5,
        november: 5.5,
        november + timedelta(hours=1): 1.0,
    }
    async_import_statistics(hass, StatisticMetaData(
        source="recorder", statistic_id=METER_PEAK, name=None, unit_of_measurement="W",
        unit_class="power", has_sum=False, mean_type=StatisticMeanType.ARITHMETIC,
    ), [
        StatisticData(start=start, mean=peak * 1000, min=peak * 1000, max=peak * 1000)
        for start, peak in kw.items()
    ])
    await async_wait_recording_done(hass)

    plan = {**DATA, "tariff": "peaky", "area": "all"}
    entry = await setup_fuel(
        hass, plan, options={CONF_IMPORT_ENERGY: METER, CONF_PEAK_METER: METER_PEAK}
    )
    await hass.async_block_till_done(wait_background_tasks=True)

    assert coordinator_of(entry).data.month_peaks == {
        date(2026, 10, 1): Decimal("5.5"), date(2026, 11, 1): Decimal("1.0"),
    }
