"""Tests for the unit of the Last charge cost sensor.

The unit is the currency the newest charge is paid in. The sensor is
monetary, and Home Assistant warns about the statistics of one whose unit
changes, so the unit must change only when the currency does.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from homeassistant.components.sensor import SensorExtraStoredData
from homeassistant.core import State
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant.common import mock_restore_cache_with_extra_data

from custom_components.monta.const import DOMAIN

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
COST_SUFFIX = f"{CHARGE_POINT_ID}_charge_cost"


@pytest.fixture
def initial_charge_points() -> dict[int, ChargePoint]:
    """Start with one charger."""
    return {CHARGE_POINT_ID: make_charge_point(CHARGE_POINT_ID)}


def cost_unit(hass: HomeAssistant, entry: MockConfigEntry) -> str | None:
    """Return the unit the Last charge cost sensor reports."""
    entity_id = entity_id_for(hass, "sensor", entry, COST_SUFFIX)
    assert entity_id is not None
    state = hass.states.get(entity_id)
    assert state is not None
    return state.attributes.get("unit_of_measurement")


async def test_cost_keeps_its_currency_for_a_charge_without_one(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    clients: list[FakeMontaClient],
    mock_client: None,  # noqa: ARG001
) -> None:
    """A newer charge without a currency, just started, keeps the unit."""
    await setup_entry(hass, config_entry)
    clients[0].charges = [
        make_charge(1, CHARGE_POINT_ID, "charging", cost=40, currency="dkk"),
    ]
    await refresh(hass, config_entry)
    assert cost_unit(hass, config_entry) == "DKK"

    clients[0].charges.append(make_charge(2, CHARGE_POINT_ID, "starting"))
    await refresh(hass, config_entry)

    assert cost_unit(hass, config_entry) == "DKK"


async def test_cost_follows_a_change_of_currency(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    clients: list[FakeMontaClient],
    mock_client: None,  # noqa: ARG001
) -> None:
    """A charge paid in another currency does change the unit."""
    await setup_entry(hass, config_entry)
    clients[0].charges = [
        make_charge(1, CHARGE_POINT_ID, "charging", cost=40, currency="dkk"),
    ]
    await refresh(hass, config_entry)

    clients[0].charges.append(
        make_charge(2, CHARGE_POINT_ID, "charging", cost=5, currency="eur"),
    )
    await refresh(hass, config_entry)

    assert cost_unit(hass, config_entry) == "EUR"


async def test_cost_keeps_its_currency_across_a_restart(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    mock_client: None,  # noqa: ARG001
) -> None:
    """After a restart the unit is the one from before, not unknown.

    The charger has no charge with a currency to read it from.
    """
    config_entry.add_to_hass(hass)
    entity_id = er.async_get(hass).async_get_or_create(
        "sensor",
        DOMAIN,
        f"{config_entry.entry_id}_{COST_SUFFIX}",
        config_entry=config_entry,
    ).entity_id
    mock_restore_cache_with_extra_data(
        hass,
        [
            (
                State(entity_id, "40"),
                SensorExtraStoredData(
                    native_value=40, native_unit_of_measurement="DKK",
                ).as_dict(),
            ),
        ],
    )

    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()

    assert cost_unit(hass, config_entry) == "DKK"
