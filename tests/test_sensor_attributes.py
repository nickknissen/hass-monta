"""Tests for what the charge and wallet sensors leave out of the recorder.

The Last charge and Latest wallet transactions sensors carry large
attributes. The recorder writes attributes on every state change, and drops
any over 16 KB with a warning, so these are kept out of it.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import TYPE_CHECKING

import pytest
from homeassistant.const import MATCH_ALL
from monta.models import WalletTransaction

from .conftest import (
    entity_id_for,
    make_charge,
    make_charge_point,
    refresh,
    setup_entry,
)

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant, State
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
    await refresh(hass, config_entry, "transaction")

    state = sensor_state(hass, config_entry, "latest_wallet_transactions")

    assert state.state == "complete"
    assert len(state.attributes["transactions"]) == 1
    assert "transactions" in unrecorded(state)
