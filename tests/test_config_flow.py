"""Tests for adding a Monta account and changing it afterwards (issue #372)."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import TYPE_CHECKING
from unittest.mock import MagicMock, patch

import pytest
import voluptuous as vol
from homeassistant.config_entries import SOURCE_USER
from homeassistant.const import CONF_CLIENT_ID, CONF_CLIENT_SECRET
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from custom_components.monta.const import DOMAIN

from .conftest import CLIENT_ID, CLIENT_SECRET, setup_entry, token_response

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant
    from pytest_homeassistant.common import MockConfigEntry


INTERVALS = {
    "scan_interval_charge_points": 300,
    "scan_interval_wallet": 600,
    "scan_interval_transactions": 600,
}


@pytest.fixture(autouse=True)
def no_platforms():  # noqa: ANN201
    """Keep the entities out of these tests, they are about the flows."""
    with patch("custom_components.monta.PLATFORMS", []):
        yield


def suggested_values(result: dict) -> dict:
    """Return every value the form would show the browser before input."""
    values = {}
    for key in result["data_schema"].schema:
        default = key.default() if key.default is not vol.UNDEFINED else None
        suggested = (key.description or {}).get("suggested_value")
        values[str(key)] = suggested if suggested is not None else default
    return values


async def setup_account_entry(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    """Set up the entry as one added after it carried the account's id."""
    entry.add_to_hass(hass)
    hass.config_entries.async_update_entry(entry, unique_id="user-1")
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


def credentials_belong_to(mock_credential_check: MagicMock, user_id: str) -> None:
    """Make the credential check report the given Monta user."""
    token = token_response()
    token.user_id = user_id
    mock_credential_check.return_value.async_request_token.return_value = token


async def start_user_flow(hass: HomeAssistant, client_id: str = CLIENT_ID) -> dict:
    """Fill in the form for adding an account."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER},
    )
    return await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {CONF_CLIENT_ID: client_id, CONF_CLIENT_SECRET: CLIENT_SECRET, **INTERVALS},
    )


async def reauthenticate(hass: HomeAssistant, entry: MockConfigEntry) -> dict:
    """Run reauthentication with new credentials to completion."""
    result = await entry.start_reauth_flow(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {CONF_CLIENT_ID: "new-id", CONF_CLIENT_SECRET: "new-secret"},
    )
    await hass.async_block_till_done()
    return result


async def save_options(
    hass: HomeAssistant, entry: MockConfigEntry, credentials: dict,
) -> dict:
    """Submit the options form with the given credentials fields."""
    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {**credentials, **INTERVALS},
    )
    await hass.async_block_till_done()
    return result


async def test_options_form_does_not_send_the_secret_to_the_browser(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    mock_client: None,  # noqa: ARG001
) -> None:
    """The stored client secret is not part of the form the frontend gets."""
    await setup_entry(hass, config_entry)

    result = await hass.config_entries.options.async_init(config_entry.entry_id)

    assert result["type"] is FlowResultType.FORM
    values = suggested_values(result)
    assert values[CONF_CLIENT_ID] == CLIENT_ID
    assert CLIENT_SECRET not in values.values()


@pytest.mark.parametrize("blank", [{}, {CONF_CLIENT_SECRET: ""}])
async def test_options_keep_the_stored_secret_when_left_blank(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    mock_client: None,  # noqa: ARG001
    mock_credential_check: MagicMock,
    blank: dict,
) -> None:
    """Saving the options without retyping the secret keeps the stored one.

    The form no longer shows the secret, so a blank field means "unchanged",
    and credentials that did not change are not checked again.
    """
    await setup_entry(hass, config_entry)

    result = await save_options(
        hass, config_entry, {CONF_CLIENT_ID: CLIENT_ID, **blank},
    )

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert config_entry.data[CONF_CLIENT_SECRET] == CLIENT_SECRET
    assert config_entry.options["scan_interval_charge_points"] == 300
    assert CONF_CLIENT_SECRET not in config_entry.options
    mock_credential_check.assert_not_called()


async def test_checking_credentials_uses_the_shared_http_session(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    mock_client: None,  # noqa: ARG001
    mock_credential_check: MagicMock,
) -> None:
    """Each check borrows Home Assistant's session instead of opening one.

    A session made for the check stays open until Home Assistant stops, so
    every attempt at the form would leave another one behind.
    """
    await start_user_flow(hass)
    await setup_entry(hass, config_entry)
    await reauthenticate(hass, config_entry)
    await save_options(
        hass,
        config_entry,
        {CONF_CLIENT_ID: "newer-id", CONF_CLIENT_SECRET: "newer-secret"},
    )

    shared = async_get_clientsession(hass)
    sessions = [call.kwargs["session"] for call in mock_credential_check.call_args_list]
    assert len(sessions) == 3
    assert all(session is shared for session in sessions)


async def test_adding_an_account_keys_the_entry_by_the_monta_user(
    hass: HomeAssistant,
    mock_client: None,  # noqa: ARG001
    mock_credential_check: MagicMock,  # noqa: ARG001
) -> None:
    """The new entry is identified by the account the credentials belong to."""
    result = await start_user_flow(hass)
    await hass.async_block_till_done()

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["result"].unique_id == "user-1"


async def test_the_same_account_cannot_be_added_twice(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    mock_client: None,  # noqa: ARG001
    mock_credential_check: MagicMock,  # noqa: ARG001
) -> None:
    """A second entry for one account would duplicate every entity."""
    await setup_account_entry(hass, config_entry)

    result = await start_user_flow(hass, client_id="another-api-client")

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"
    assert len(hass.config_entries.async_entries(DOMAIN)) == 1


async def test_an_entry_from_before_unique_ids_still_blocks_its_client_id(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    mock_client: None,  # noqa: ARG001
    mock_credential_check: MagicMock,  # noqa: ARG001
) -> None:
    """Entries added before this fix have no unique id to compare against.

    Their client id is the next best thing: the same API client is the same
    account.
    """
    config_entry.add_to_hass(hass)
    assert config_entry.unique_id is None

    result = await start_user_flow(hass)

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"


async def test_reauth_refuses_credentials_for_another_account(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    mock_client: None,  # noqa: ARG001
    mock_credential_check: MagicMock,
) -> None:
    """Reauthenticating must not quietly turn the entry into another account."""
    await setup_account_entry(hass, config_entry)
    credentials_belong_to(mock_credential_check, "user-2")

    result = await reauthenticate(hass, config_entry)

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "wrong_account"
    assert config_entry.data[CONF_CLIENT_ID] == CLIENT_ID


async def test_reauth_gives_an_older_entry_its_unique_id(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    mock_client: None,  # noqa: ARG001
    mock_credential_check: MagicMock,  # noqa: ARG001
) -> None:
    """An entry from before unique ids learns its account when reauthenticated.

    It has nothing to compare the new credentials against, so it accepts them
    and keeps the account they belong to from then on.
    """
    await setup_entry(hass, config_entry)

    result = await reauthenticate(hass, config_entry)

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reauth_successful"
    assert config_entry.unique_id == "user-1"
    assert config_entry.data[CONF_CLIENT_ID] == "new-id"


async def test_options_refuse_credentials_for_another_account(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    mock_client: None,  # noqa: ARG001
    mock_credential_check: MagicMock,
) -> None:
    """New credentials in the options must still belong to the entry's account."""
    await setup_account_entry(hass, config_entry)
    credentials_belong_to(mock_credential_check, "user-2")

    result = await save_options(
        hass,
        config_entry,
        {CONF_CLIENT_ID: "new-id", CONF_CLIENT_SECRET: "new-secret"},
    )

    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "wrong_account"}
    assert config_entry.data[CONF_CLIENT_ID] == CLIENT_ID


def placeholders_used(section: str, step: str) -> set[str]:
    """Return the placeholders a form's English text uses."""
    strings = json.loads(
        (Path(__file__).parent.parent / "custom_components/monta/strings.json")
        .read_text(encoding="utf-8"),
    )
    form = strings[section]["step"][step]
    texts = [form.get("description", ""), *form.get("data_description", {}).values()]
    return {name for text in texts for name in re.findall(r"{(\w+)}", text)}


async def test_every_form_fills_in_its_placeholders(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    mock_client: None,  # noqa: ARG001
) -> None:
    """A placeholder left unfilled shows up as raw {name} text in the dialog."""
    await setup_account_entry(hass, config_entry)

    forms = {
        ("config", "user"): await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": SOURCE_USER},
        ),
        ("config", "reauth_confirm"): await config_entry.start_reauth_flow(hass),
        ("options", "init"): await hass.config_entries.options.async_init(
            config_entry.entry_id,
        ),
    }

    for (section, step), result in forms.items():
        assert result["step_id"] == step
        used = placeholders_used(section, step)
        assert used
        assert used <= set(result["description_placeholders"] or {})
