"""Tests for how the charge point coordinator fetches charges.

After a complete fetch the integration asks Monta only for active charges
(in progress, or completed in the last 15 minutes) instead of the latest
hundred, and merges them into what it already knows. That must not cost a
charger its newest charge, and a long gap between polls must not let a
charge start and finish unseen.
"""

from __future__ import annotations

from datetime import timedelta
from typing import TYPE_CHECKING

import pytest

from custom_components.monta.const import DOMAIN

from .conftest import make_charge, make_charge_point, refresh, setup_entry

if TYPE_CHECKING:
    from unittest.mock import MagicMock

    from freezegun.api import FrozenDateTimeFactory
    from homeassistant.core import HomeAssistant
    from monta.models import ChargePoint
    from pytest_homeassistant.common import MockConfigEntry

    from .conftest import FakeMontaClient

CHARGER = 7
BULK_LATEST = (None, False)
BULK_ACTIVE = (None, True)


@pytest.fixture
def initial_charge_points() -> dict[int, ChargePoint]:
    """Start with one charger."""
    return {CHARGER: make_charge_point(CHARGER)}


def charge_ids(hass: HomeAssistant, entry: MockConfigEntry) -> list[int]:
    """Return the ids of the charger's known charges, newest first."""
    coordinator = hass.data[DOMAIN][entry.entry_id]["charge_point"]
    return [charge.id for charge in coordinator.data[CHARGER].charges]


def newest_state(hass: HomeAssistant, entry: MockConfigEntry) -> str:
    """Return the state of the charger's newest known charge."""
    coordinator = hass.data[DOMAIN][entry.entry_id]["charge_point"]
    return coordinator.data[CHARGER].charges[0].state


def bulk_requests(client: FakeMontaClient) -> list[tuple[int | None, bool]]:
    """Return the account-wide charges requests, in order."""
    return [r for r in client.charges_requests if r[0] is None]


async def test_polls_after_the_first_ask_only_for_active_charges(
    hass: HomeAssistant,
    mock_client: MagicMock,  # noqa: ARG001
    clients: list[FakeMontaClient],
    config_entry: MockConfigEntry,
) -> None:
    """The first fetch takes the latest charges, later ones the active ones."""
    await setup_entry(hass, config_entry)
    client = clients[0]

    await refresh(hass, config_entry)
    await refresh(hass, config_entry)

    assert bulk_requests(client) == [BULK_LATEST, BULK_ACTIVE, BULK_ACTIVE]


async def test_a_long_gap_fetches_the_latest_charges_again(
    hass: HomeAssistant,
    mock_client: MagicMock,  # noqa: ARG001
    clients: list[FakeMontaClient],
    config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    """A charge could start and finish unseen in a gap, so ask for all."""
    await setup_entry(hass, config_entry)
    client = clients[0]

    # Started and completed while nobody polled; Monta no longer counts it
    # as active.
    client.charges = [make_charge(1, CHARGER, "completed")]
    freezer.tick(timedelta(minutes=20))
    await refresh(hass, config_entry)

    assert bulk_requests(client)[-1] == BULK_LATEST
    assert charge_ids(hass, config_entry) == [1]


async def test_a_charge_is_followed_until_it_completes(
    hass: HomeAssistant,
    mock_client: MagicMock,  # noqa: ARG001
    clients: list[FakeMontaClient],
    config_entry: MockConfigEntry,
) -> None:
    """The active fetch picks up a new charge and sees it end."""
    await setup_entry(hass, config_entry)
    client = clients[0]

    client.charges = [make_charge(1, CHARGER, "charging")]
    await refresh(hass, config_entry)
    assert newest_state(hass, config_entry) == "charging"

    client.charges = [make_charge(1, CHARGER, "completed")]
    client.recently_completed = {1}
    await refresh(hass, config_entry)
    assert newest_state(hass, config_entry) == "completed"

    # Out of the active window: the charger keeps its last charge.
    client.recently_completed = set()
    await refresh(hass, config_entry)
    assert newest_state(hass, config_entry) == "completed"
    assert bulk_requests(client)[-1] == BULK_ACTIVE


async def test_an_old_open_charge_does_not_hide_the_newest(
    hass: HomeAssistant,
    mock_client: MagicMock,  # noqa: ARG001
    clients: list[FakeMontaClient],
    config_entry: MockConfigEntry,
) -> None:
    """A stopped charge Monta never completed stays active forever.

    The active batch then holds only that old charge for the charger; the
    newer, completed charge must stay the one the sensors report.
    """
    await setup_entry(hass, config_entry)
    client = clients[0]
    client.charges = [
        make_charge(1, CHARGER, "stopped"),
        make_charge(2, CHARGER, "completed"),
    ]
    # Let the next poll take the latest charges, as a first fetch would.
    coordinator = hass.data[DOMAIN][config_entry.entry_id]["charge_point"]
    coordinator._last_charges_fetch = None  # noqa: SLF001
    await refresh(hass, config_entry)
    assert charge_ids(hass, config_entry) == [2, 1]

    await refresh(hass, config_entry)

    assert bulk_requests(client)[-1] == BULK_ACTIVE
    assert charge_ids(hass, config_entry) == [2, 1]
