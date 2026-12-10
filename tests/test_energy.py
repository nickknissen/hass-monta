"""Tests for the Meter Reading sensor that feeds the Energy dashboard.

The sensor is total_increasing, and Home Assistant reads any drop in such a
sensor as a meter reset and counts what follows a second time. A reading
that falls back, even briefly, overstates the energy charged.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from homeassistant.components.sensor import SensorExtraStoredData
from homeassistant.core import State
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant.common import mock_restore_cache_with_extra_data

from custom_components.monta.const import DOMAIN
from custom_components.monta.sensor import charge_meter_reading

from .conftest import (
    entity_id_for,
    make_charge,
    make_charge_point,
    refresh,
    setup_entry,
)

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant
    from monta.models import ChargePoint
    from pytest_homeassistant.common import MockConfigEntry

    from .conftest import FakeMontaClient

CHARGE_POINT_ID = 7
METER_SUFFIX = f"{CHARGE_POINT_ID}_charge_meter_reading"


@pytest.fixture
def initial_charge_points() -> dict[int, ChargePoint]:
    """Start with one charger whose own reading is the stale unplug value."""
    return {
        CHARGE_POINT_ID: make_charge_point(
            CHARGE_POINT_ID, "busy-charging", last_meter_reading_kwh=100,
        ),
    }


def meter_state(hass: HomeAssistant, entry: MockConfigEntry) -> float:
    """Return the Meter Reading sensor's state as a number."""
    entity_id = entity_id_for(hass, "sensor", entry, METER_SUFFIX)
    assert entity_id is not None
    return float(hass.states.get(entity_id).state)


def test_reading_uses_the_highest_meter_value_on_offer() -> None:
    """A newest charge without meter data must not hide the running total.

    Monta can list a just-started charge before it carries startMeterKwh.
    Reading only that charge fell back to lastMeterReadingKwh, which Monta
    refreshes only on unplug, and so dropped below the previous reading.
    """
    charge_point = make_charge_point(CHARGE_POINT_ID, last_meter_reading_kwh=100)
    charge_point.charges = [
        make_charge(2, CHARGE_POINT_ID, "starting"),
        make_charge(
            1, CHARGE_POINT_ID, "completed", start_meter_kwh=100, consumed_kwh=12,
        ),
    ]

    assert charge_meter_reading(charge_point) == 112


def test_reading_counts_the_end_reading_of_a_finished_charge() -> None:
    """A finished charge's end reading is a reading of the meter too."""
    charge_point = make_charge_point(CHARGE_POINT_ID, last_meter_reading_kwh=100)
    charge_point.charges = [
        make_charge(1, CHARGE_POINT_ID, "completed", end_meter_kwh=114),
    ]

    assert charge_meter_reading(charge_point) == 114


def test_reading_without_any_meter_data_is_unknown() -> None:
    """With nothing to read, the sensor reports nothing rather than zero."""
    assert charge_meter_reading(make_charge_point(CHARGE_POINT_ID)) is None


async def test_sensor_never_reports_a_lower_reading(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    clients: list[FakeMontaClient],
    mock_client: None,  # noqa: ARG001
) -> None:
    """A lower reading from Monta is held at the highest one reported.

    The charge carrying the running total drops out of the data, leaving
    only the stale lastMeterReadingKwh, as on a cycle where the charge list
    comes back short.
    """
    await setup_entry(hass, config_entry)
    clients[0].charges = [
        make_charge(
            1, CHARGE_POINT_ID, "charging", start_meter_kwh=100, consumed_kwh=8,
        ),
    ]
    await refresh(hass, config_entry)
    assert meter_state(hass, config_entry) == 108

    coordinator = hass.data[DOMAIN][config_entry.entry_id]["charge_point"]
    coordinator.data[CHARGE_POINT_ID].charges = []
    coordinator.async_update_listeners()
    await hass.async_block_till_done()

    assert meter_state(hass, config_entry) == 108


async def test_sensor_keeps_rising_after_holding(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    clients: list[FakeMontaClient],
    mock_client: None,  # noqa: ARG001
) -> None:
    """Holding a value must not stop the sensor from following real growth."""
    await setup_entry(hass, config_entry)
    assert meter_state(hass, config_entry) == 100

    clients[0].charges = [
        make_charge(
            1, CHARGE_POINT_ID, "charging", start_meter_kwh=100, consumed_kwh=3,
        ),
    ]
    await refresh(hass, config_entry)

    assert meter_state(hass, config_entry) == 103


async def test_sensor_keeps_its_reading_across_a_restart(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    mock_client: None,  # noqa: ARG001
) -> None:
    """A stale reading straight after a restart must not slip in a drop.

    The charger reports only its unplug value of 100 kWh, while 120.5 kWh
    had been reported before the restart.
    """
    config_entry.add_to_hass(hass)
    entity_id = er.async_get(hass).async_get_or_create(
        "sensor",
        DOMAIN,
        f"{config_entry.entry_id}_{METER_SUFFIX}",
        config_entry=config_entry,
    ).entity_id
    mock_restore_cache_with_extra_data(
        hass,
        [
            (
                State(entity_id, "120.5"),
                SensorExtraStoredData(
                    native_value=120.5, native_unit_of_measurement="kWh",
                ).as_dict(),
            ),
        ],
    )

    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()

    assert float(hass.states.get(entity_id).state) == 120.5
