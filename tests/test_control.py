"""Tests for starting and stopping charges from the switch and the services.

A command has to report what really happened: the switch must not hold a
guessed state until the next poll, a failure must reach the user as a
readable error, and refused credentials must start reauthentication.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import probatio
import pytest
from homeassistant.config_entries import SOURCE_REAUTH
from homeassistant.const import (
    ATTR_ENTITY_ID,
    SERVICE_TURN_OFF,
    SERVICE_TURN_ON,
    STATE_OFF,
    STATE_ON,
)
from homeassistant.exceptions import HomeAssistantError
from homeassistant.util import dt as dt_util
from monta import MontaApiClientAuthenticationError, MontaApiClientError
from pytest_homeassistant.common import async_fire_time_changed

from custom_components.monta.const import DOMAIN
from custom_components.monta.coordinator import COMMAND_CONFIRM_DELAY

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
    """Start with one idle charger."""
    return {CHARGE_POINT_ID: make_charge_point(CHARGE_POINT_ID)}


@pytest.fixture
async def client(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    clients: list[FakeMontaClient],
    mock_client: None,  # noqa: ARG001
) -> FakeMontaClient:
    """Set up the entry and return the client it talks through."""
    await setup_entry(hass, config_entry)
    return clients[0]


def switch_id(hass: HomeAssistant, entry: MockConfigEntry) -> str:
    """Return the charger's Start/Stop switch."""
    entity_id = entity_id_for(hass, "switch", entry, f"{CHARGE_POINT_ID}_charger")
    assert entity_id is not None
    return entity_id


def set_state(client: FakeMontaClient, state: str) -> None:
    """Change what Monta reports for the charger."""
    client.charge_points[CHARGE_POINT_ID].state = state


async def press(hass: HomeAssistant, entity_id: str, service: str) -> None:
    """Turn the switch on or off, raising what the action raises."""
    await hass.services.async_call(
        "switch", service, {ATTR_ENTITY_ID: entity_id}, blocking=True,
    )


async def pass_confirm_delay(hass: HomeAssistant) -> None:
    """Let the confirmation window close and its refresh run."""
    async_fire_time_changed(hass, dt_util.utcnow() + COMMAND_CONFIRM_DELAY)
    await hass.async_block_till_done()


async def test_switch_shows_the_start_until_monta_can_confirm_it(
    hass: HomeAssistant, config_entry: MockConfigEntry, client: FakeMontaClient,
) -> None:
    """A poll right after the command must not flip the switch back."""
    entity_id = switch_id(hass, config_entry)

    await press(hass, entity_id, SERVICE_TURN_ON)
    assert client.started == [CHARGE_POINT_ID]
    assert hass.states.get(entity_id).state == STATE_ON

    # Monta has not caught up yet: the poll still says available.
    await refresh(hass, config_entry)
    assert hass.states.get(entity_id).state == STATE_ON


async def test_switch_shows_monta_state_once_the_window_closes(
    hass: HomeAssistant, config_entry: MockConfigEntry, client: FakeMontaClient,
) -> None:
    """The guess is dropped within seconds, not at the next scheduled poll.

    Monta never started the charge here, so the switch must go back off as
    soon as the confirmation refresh comes in.
    """
    entity_id = switch_id(hass, config_entry)
    requests_before = client.request_calls

    await press(hass, entity_id, SERVICE_TURN_ON)
    await pass_confirm_delay(hass)

    assert client.request_calls > requests_before + 1, "no confirmation refresh"
    assert hass.states.get(entity_id).state == STATE_OFF


async def test_switch_follows_a_confirmed_start(
    hass: HomeAssistant, config_entry: MockConfigEntry, client: FakeMontaClient,
) -> None:
    """Once Monta reports the session, the switch stays on by its own data."""
    entity_id = switch_id(hass, config_entry)

    await press(hass, entity_id, SERVICE_TURN_ON)
    set_state(client, "busy-charging")
    await pass_confirm_delay(hass)

    assert hass.states.get(entity_id).state == STATE_ON


async def test_starting_on_an_open_session_is_refused_before_monta(
    hass: HomeAssistant, config_entry: MockConfigEntry, client: FakeMontaClient,
) -> None:
    """A paused session is still a session, and Monta answers a 412."""
    set_state(client, "busy-non-charging")
    await refresh(hass, config_entry)
    requests_before = client.request_calls

    with pytest.raises(HomeAssistantError, match="already has a charge session"):
        await hass.services.async_call(
            DOMAIN,
            "start_charging",
            {"charge_point_id": CHARGE_POINT_ID},
            blocking=True,
        )
    assert client.started == []
    assert client.request_calls == requests_before


async def test_stop_targets_the_open_charge(
    hass: HomeAssistant, config_entry: MockConfigEntry, client: FakeMontaClient,
) -> None:
    """The charge to stop is the open one, not merely the newest."""
    set_state(client, "busy-charging")
    client.charges = [
        make_charge(5, CHARGE_POINT_ID, "completed"),
        make_charge(4, CHARGE_POINT_ID, "charging"),
    ]
    await refresh(hass, config_entry)

    await press(hass, switch_id(hass, config_entry), SERVICE_TURN_OFF)

    assert client.stopped == [4]


async def test_stop_without_an_open_charge_says_so(
    hass: HomeAssistant, config_entry: MockConfigEntry, client: FakeMontaClient,
) -> None:
    """A finished charge is not sent to Monta to be stopped a second time."""
    set_state(client, "busy-charging")
    client.charges = [make_charge(5, CHARGE_POINT_ID, "completed")]
    await refresh(hass, config_entry)

    with pytest.raises(HomeAssistantError, match="has no open charge"):
        await press(hass, switch_id(hass, config_entry), SERVICE_TURN_OFF)
    assert client.stopped == []


async def test_api_failure_reaches_the_user_as_a_readable_error(
    hass: HomeAssistant, config_entry: MockConfigEntry, client: FakeMontaClient,
) -> None:
    """The action raises HomeAssistantError with Monta's reason in it."""
    entity_id = switch_id(hass, config_entry)
    client.command_error = MontaApiClientError("Charger is offline")

    with pytest.raises(HomeAssistantError, match="Charger is offline"):
        await press(hass, entity_id, SERVICE_TURN_ON)
    assert hass.states.get(entity_id).state == STATE_OFF


async def test_refused_credentials_during_a_command_start_reauth(
    hass: HomeAssistant, config_entry: MockConfigEntry, client: FakeMontaClient,
) -> None:
    """Credentials Monta no longer accepts are put to the user to fix."""
    client.command_error = MontaApiClientAuthenticationError("Unauthorized")
    client.credentials_accepted = False

    with pytest.raises(HomeAssistantError, match="no longer accepts"):
        await press(hass, switch_id(hass, config_entry), SERVICE_TURN_ON)
    await hass.async_block_till_done()

    assert [
        flow
        for flow in hass.config_entries.flow.async_progress()
        if flow["context"].get("source") == SOURCE_REAUTH
    ]


async def test_service_refuses_a_call_without_a_charge_point(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,  # noqa: ARG001
    client: FakeMontaClient,
) -> None:
    """The service schema turns the call away before anything reaches Monta."""
    with pytest.raises(probatio.Invalid):
        await hass.services.async_call(
            DOMAIN, "start_charging", {}, blocking=True,
        )

    assert client.started == []


async def test_service_refreshes_once_monta_can_report_the_command(
    hass: HomeAssistant, config_entry: MockConfigEntry, client: FakeMontaClient,
) -> None:
    """A service call is followed by a refresh, not left to the next poll."""
    await hass.services.async_call(
        DOMAIN,
        "start_charging",
        {"charge_point_id": CHARGE_POINT_ID},
        blocking=True,
    )
    set_state(client, "busy-charging")
    await pass_confirm_delay(hass)

    coordinator = hass.data[DOMAIN][config_entry.entry_id]["charge_point"]
    assert coordinator.data[CHARGE_POINT_ID].state == "busy-charging"


async def test_start_after_stop_rechecks_live_state_and_starts_once_available(
    hass: HomeAssistant, config_entry: MockConfigEntry, client: FakeMontaClient,
) -> None:
    """A start after an unconfirmed stop succeeds once Monta is available."""
    set_state(client, "busy-scheduled")
    client.charges = [make_charge(12, CHARGE_POINT_ID, "scheduled")]
    await refresh(hass, config_entry)
    entity_id = switch_id(hass, config_entry)

    await press(hass, entity_id, SERVICE_TURN_OFF)
    assert client.stopped == [12]
    assert hass.states.get(entity_id).state == STATE_OFF

    # Monta finishes cancelling before the 15s confirmation refresh runs.
    set_state(client, "available")
    await press(hass, entity_id, SERVICE_TURN_ON)

    assert client.started == [CHARGE_POINT_ID]
    assert hass.states.get(entity_id).state == STATE_ON


async def test_start_after_stop_still_refuses_while_monta_is_closing(
    hass: HomeAssistant, config_entry: MockConfigEntry, client: FakeMontaClient,
) -> None:
    """If Monta has not finished closing the stopped session, start is refused."""
    set_state(client, "busy-scheduled")
    client.charges = [make_charge(12, CHARGE_POINT_ID, "scheduled")]
    await refresh(hass, config_entry)
    entity_id = switch_id(hass, config_entry)

    await press(hass, entity_id, SERVICE_TURN_OFF)

    # Immediate start while Monta still reports busy-scheduled must refuse
    # locally rather than sending a doomed POST /charges (HTTP 412).
    with pytest.raises(HomeAssistantError, match="already has a charge session"):
        await press(hass, entity_id, SERVICE_TURN_ON)
    assert client.started == []

    # Once Monta finishes closing, a follow-up start succeeds.
    set_state(client, "available")
    await press(hass, entity_id, SERVICE_TURN_ON)
    assert client.started == [CHARGE_POINT_ID]
    assert hass.states.get(entity_id).state == STATE_ON


async def test_start_after_stop_handles_slow_close_beyond_confirm_delay(
    hass: HomeAssistant, config_entry: MockConfigEntry, client: FakeMontaClient,
) -> None:
    """If a stop settles after the 15s confirmation refresh, start still works."""
    set_state(client, "busy-charging")
    client.charges = [make_charge(12, CHARGE_POINT_ID, "charging")]
    await refresh(hass, config_entry)
    entity_id = switch_id(hass, config_entry)

    await press(hass, entity_id, SERVICE_TURN_OFF)
    # Confirmation refresh runs while Monta is still finishing OCPP stop.
    await pass_confirm_delay(hass)
    assert hass.states.get(entity_id).state == STATE_ON

    # Monta finishes closing before the next scheduled poll.
    set_state(client, "available")
    await press(hass, entity_id, SERVICE_TURN_ON)
    assert client.started == [CHARGE_POINT_ID]


async def test_start_after_stop_refuses_if_charger_became_unreachable(
    hass: HomeAssistant, config_entry: MockConfigEntry, client: FakeMontaClient,
) -> None:
    """A live recheck that finds an unreachable charger still refuses cleanly."""
    set_state(client, "busy-scheduled")
    client.charges = [make_charge(12, CHARGE_POINT_ID, "scheduled")]
    await refresh(hass, config_entry)
    entity_id = switch_id(hass, config_entry)

    await press(hass, entity_id, SERVICE_TURN_OFF)
    set_state(client, "disconnected")

    with pytest.raises(HomeAssistantError, match="is disconnected"):
        await press(hass, entity_id, SERVICE_TURN_ON)
    assert client.started == []
    coordinator = hass.data[DOMAIN][config_entry.entry_id]["charge_point"]
    assert coordinator.data[CHARGE_POINT_ID].state == "busy-scheduled"

    # If the charger comes back online before the next poll, start still works.
    set_state(client, "available")
    await press(hass, entity_id, SERVICE_TURN_ON)
    assert client.started == [CHARGE_POINT_ID]
