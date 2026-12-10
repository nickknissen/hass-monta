"""Tests for entity names.

The names come from the translations, and must stay what they were when they
were hard-coded, so existing installs keep their entity ids and names.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from .conftest import entity_id_for, make_charge_point, setup_entry

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant
    from monta.models import ChargePoint
    from pytest_homeassistant.common import MockConfigEntry

CHARGE_POINT_ID = 7


@pytest.fixture
def initial_charge_points() -> dict[int, ChargePoint]:
    """Start with one charger."""
    return {CHARGE_POINT_ID: make_charge_point(CHARGE_POINT_ID)}


@pytest.mark.parametrize(
    ("platform", "suffix", "entity_id", "friendly_name"),
    [
        (
            "binary_sensor",
            f"{CHARGE_POINT_ID}_cable_plugged_in",
            "binary_sensor.monta_charger_7_cable_plugged_in",
            "Monta - Charger 7 Cable Plugged In",
        ),
        (
            "switch",
            f"{CHARGE_POINT_ID}_charger",
            "switch.monta_charger_7_start_stop",
            "Monta - Charger 7 Start/Stop",
        ),
        (
            "sensor",
            "wallet_amount",
            "sensor.monta_account_user_1_personal_wallet",
            "Monta account user-1 Personal wallet",
        ),
        (
            "sensor",
            "latest_wallet_transactions",
            "sensor.monta_account_user_1_latest_wallet_transactions",
            "Monta account user-1 Latest wallet transactions",
        ),
    ],
)
async def test_names_are_unchanged(  # noqa: PLR0913
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    mock_client: None,  # noqa: ARG001
    platform: str,
    suffix: str,
    entity_id: str,
    friendly_name: str,
) -> None:
    """Translated names give the same entity id and name as before."""
    await setup_entry(hass, config_entry)

    assert entity_id_for(hass, platform, config_entry, suffix) == entity_id
    assert hass.states.get(entity_id).attributes["friendly_name"] == friendly_name
