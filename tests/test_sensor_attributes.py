"""Tests for what the charge and wallet sensors leave out of the recorder.

The Last charge and Latest wallet transactions sensors carry large
attributes. The recorder writes attributes on every state change, and drops
any over 16 KB with a warning, so these are kept out of it.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import TYPE_CHECKING

import pytest
from homeassistant.components.sensor import SensorExtraStoredData
from homeassistant.const import MATCH_ALL
from homeassistant.core import State
from homeassistant.helpers import entity_registry as er
from monta.models import WalletTransaction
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


@pytest.fixture
def initial_charge_points() -> dict[int, ChargePoint]:
    """Start with one charger."""
    return {CHARGE_POINT_ID: make_charge_point(CHARGE_POINT_ID)}


def sensor_state(hass: HomeAssistant, entry: MockConfigEntry, suffix: str) -> State:
    """Return the state of the sensor registered under the suffix."""
    entity_id = entity_id_for(hass, "sensor", entry, suffix)
    assert entity_id is not None
    state = hass.states.get(entity_id)
    assert state is not None
    return state


def unrecorded(state: State) -> frozenset[str]:
    """Return the attributes the recorder leaves out of a state."""
    assert state.state_info is not None
    return state.state_info["unrecorded_attributes"]


async def test_last_charge_attributes_are_not_recorded(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    clients: list[FakeMontaClient],
    mock_client: None,  # noqa: ARG001
) -> None:
    """The newest charge is shown as attributes but kept out of the recorder."""
    await setup_entry(hass, config_entry)
    clients[0].charges = [make_charge(1, CHARGE_POINT_ID, "charging")]
    await refresh(hass, config_entry)

    state = sensor_state(hass, config_entry, f"{CHARGE_POINT_ID}_charge_state")

    assert state.attributes["humanReadableId"] == "1"
    assert MATCH_ALL in unrecorded(state)


async def test_wallet_transactions_are_not_recorded(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    clients: list[FakeMontaClient],
    mock_client: None,  # noqa: ARG001
) -> None:
    """The transaction list is shown as an attribute but not recorded."""
    await setup_entry(hass, config_entry)
    now = datetime.now(UTC)
    clients[0].transactions = [
        WalletTransaction(
            id=1,
            state="complete",
            summary="Charge",
            from_amount=12.5,
            from_currency=None,
            to_amount=12.5,
            to_currency=None,
            exchange_rate=1,
            created_at=now,
            updated_at=now,
        ),
    ]
    coordinator = hass.data[DOMAIN][config_entry.entry_id]["transaction"]
    await coordinator.async_refresh()
    await hass.async_block_till_done()

    state = sensor_state(hass, config_entry, "latest_wallet_transactions")

    assert state.state == "complete"
    assert len(state.attributes["transactions"]) == 1
    assert "transactions" in unrecorded(state)


COST_SUFFIX = f"{CHARGE_POINT_ID}_charge_cost"


async def test_cost_keeps_its_currency_for_a_charge_without_one(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    clients: list[FakeMontaClient],
    mock_client: None,  # noqa: ARG001
) -> None:
    """A newer charge without a currency must not change the unit.

    The sensor is monetary, and Home Assistant warns about the statistics
    when the unit of one changes.
    """
    await setup_entry(hass, config_entry)
    clients[0].charges = [
        make_charge(1, CHARGE_POINT_ID, "charging", cost=40, currency="dkk"),
    ]
    await refresh(hass, config_entry)
    assert sensor_state(hass, config_entry, COST_SUFFIX).attributes[
        "unit_of_measurement"
    ] == "DKK"

    clients[0].charges.append(make_charge(2, CHARGE_POINT_ID, "starting"))
    await refresh(hass, config_entry)

    assert sensor_state(hass, config_entry, COST_SUFFIX).attributes[
        "unit_of_measurement"
    ] == "DKK"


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

    assert sensor_state(hass, config_entry, COST_SUFFIX).attributes[
        "unit_of_measurement"
    ] == "EUR"


async def test_cost_keeps_its_currency_across_a_restart(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    mock_client: None,  # noqa: ARG001
) -> None:
    """After a restart the unit is the one from before, not unknown.

    The charger's newest charge has no currency yet.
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

    state = hass.states.get(entity_id)
    assert state is not None
    assert state.attributes["unit_of_measurement"] == "DKK"
