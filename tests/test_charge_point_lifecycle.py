"""Tests for chargers joining and leaving the account, and partial failures.

The integration has to follow the account: a new charger shows up without a
reload, a charger that is gone goes unavailable instead of erroring on every
update, and an account wide endpoint failing does not keep the chargers out.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

import pytest
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import STATE_UNAVAILABLE
from homeassistant.helpers import device_registry as dr
from monta import MontaApiClientError

from custom_components.monta import async_remove_config_entry_device
from custom_components.monta.const import DOMAIN

from .conftest import entity_id_for, make_charge_point, refresh, setup_entry

if TYPE_CHECKING:
    from unittest.mock import MagicMock

    from homeassistant.core import HomeAssistant
    from monta.models import ChargePoint
    from pytest_homeassistant.common import MockConfigEntry

    from .conftest import FakeMontaClient

FIRST = 7
SECOND = 8


@pytest.fixture
def initial_charge_points() -> dict[int, ChargePoint]:
    """Start with one charger."""
    return {FIRST: make_charge_point(FIRST)}


def charger_entities(
    hass: HomeAssistant, entry: MockConfigEntry, charge_point_id: int,
) -> list[str | None]:
    """Return one entity of each platform for a charger."""
    return [
        entity_id_for(hass, "switch", entry, f"{charge_point_id}_charger"),
        entity_id_for(hass, "sensor", entry, f"{charge_point_id}_charger_state"),
        entity_id_for(
            hass, "binary_sensor", entry, f"{charge_point_id}_cable_plugged_in",
        ),
    ]


def errors_logged(caplog: pytest.LogCaptureFixture) -> list[str]:
    """Return what was logged at error level or above."""
    return [r.getMessage() for r in caplog.records if r.levelno >= logging.ERROR]


async def test_new_charger_appears_without_a_reload(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    clients: list[FakeMontaClient],
    mock_client: None,  # noqa: ARG001
) -> None:
    """A charger added to the account gets its entities on the next update."""
    await setup_entry(hass, config_entry)
    assert charger_entities(hass, config_entry, SECOND) == [None, None, None]

    clients[0].charge_points[SECOND] = make_charge_point(SECOND)
    await refresh(hass, config_entry)

    for entity_id in charger_entities(hass, config_entry, SECOND):
        assert entity_id is not None
        assert hass.states.get(entity_id).state != STATE_UNAVAILABLE
    assert len(clients) == 1, "the entry was reloaded"


async def test_known_chargers_are_not_added_twice(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    mock_client: None,  # noqa: ARG001
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Later updates leave the existing entities alone."""
    await setup_entry(hass, config_entry)
    await refresh(hass, config_entry)
    await refresh(hass, config_entry)

    assert errors_logged(caplog) == []
    assert len(hass.states.async_entity_ids("switch")) == 1


async def test_removed_charger_goes_unavailable_quietly(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    clients: list[FakeMontaClient],
    mock_client: None,  # noqa: ARG001
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A charger gone from the account must not raise on every update."""
    await setup_entry(hass, config_entry)

    del clients[0].charge_points[FIRST]
    await refresh(hass, config_entry)

    for entity_id in charger_entities(hass, config_entry, FIRST):
        assert entity_id is not None
        assert hass.states.get(entity_id).state == STATE_UNAVAILABLE
    assert errors_logged(caplog) == []


async def test_only_a_removed_charger_can_be_deleted(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    clients: list[FakeMontaClient],
    mock_client: None,  # noqa: ARG001
) -> None:
    """The user may delete a charger's device once the account lost it.

    A charger still on the account would come straight back, and the
    account device carries the wallet sensors.
    """
    await setup_entry(hass, config_entry)
    devices = dr.async_get(hass)
    charger = devices.async_get_device_by_identifier(
        (DOMAIN, str(FIRST)), config_entry.entry_id,
    )
    account = devices.async_get_device_by_identifier(
        (DOMAIN, f"account_{config_entry.entry_id}"), config_entry.entry_id,
    )
    assert charger is not None
    assert account is not None

    assert not await async_remove_config_entry_device(hass, config_entry, charger)
    assert not await async_remove_config_entry_device(hass, config_entry, account)

    del clients[0].charge_points[FIRST]
    await refresh(hass, config_entry)

    assert await async_remove_config_entry_device(hass, config_entry, charger)


async def test_wallet_failure_does_not_keep_the_chargers_out(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    mock_client: MagicMock,
) -> None:
    """An account without a personal wallet still gets its chargers.

    The wallet sensor waits as unavailable until the endpoint answers.
    """
    original = mock_client.side_effect

    def build(**kwargs: object) -> FakeMontaClient:
        client = original(**kwargs)
        client.wallet_error = MontaApiClientError("No personal wallet")
        return client

    mock_client.side_effect = build
    await setup_entry(hass, config_entry)

    assert config_entry.state is ConfigEntryState.LOADED
    for entity_id in charger_entities(hass, config_entry, FIRST):
        assert entity_id is not None
        assert hass.states.get(entity_id).state != STATE_UNAVAILABLE
    wallet = entity_id_for(hass, "sensor", config_entry, "wallet_amount")
    assert wallet is not None
    assert hass.states.get(wallet).state == STATE_UNAVAILABLE
