"""Adds config flow for Monta."""

from __future__ import annotations

from typing import TYPE_CHECKING

import voluptuous as vol
from homeassistant import config_entries
from homeassistant.const import CONF_CLIENT_ID, CONF_CLIENT_SECRET
from homeassistant.helpers import selector
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from monta import (
    MontaApiClient,
    MontaApiClientAuthenticationError,
    MontaApiClientCommunicationError,
    MontaApiClientError,
)

from .const import (
    APPLICATIONS_URL,
    CONF_SCAN_INTERVAL_CHARGE_POINTS,
    CONF_SCAN_INTERVAL_TRANSACTIONS,
    CONF_SCAN_INTERVAL_WALLET,
    DEFAULT_SCAN_INTERVAL_CHARGE_POINTS,
    DEFAULT_SCAN_INTERVAL_TRANSACTIONS,
    DEFAULT_SCAN_INTERVAL_WALLET,
    DOMAIN,
    LOGGER,
)
from .storage import async_get_token_store

if TYPE_CHECKING:
    from collections.abc import Mapping
    from typing import Any

    from homeassistant.core import HomeAssistant
    from monta.models import TokenResponse


def build_credentials_schema(defaults: dict) -> vol.Schema:
    """Build a schema asking only for credentials, as reauthentication does."""
    return vol.Schema(
        {
            vol.Required(
                CONF_CLIENT_ID,
                default=defaults.get(CONF_CLIENT_ID),
            ): selector.TextSelector(
                selector.TextSelectorConfig(type=selector.TextSelectorType.TEXT),
            ),
            vol.Required(CONF_CLIENT_SECRET): selector.TextSelector(
                selector.TextSelectorConfig(type=selector.TextSelectorType.PASSWORD),
            ),
        },
    )


def build_schema(defaults: dict, *, secret_required: bool = True) -> vol.Schema:
    """Build the configuration schema with provided defaults.

    Home Assistant 2026.11 types its forms with probatio, which replaces
    voluptuous there; voluptuous schemas still work, which is why the call
    sites tell ty to let them through until this moves to probatio.

    The client secret never gets a default: defaults are part of the schema
    the frontend receives, so a stored secret would be sent to the browser.
    Where a secret is already stored the field is optional instead, and
    leaving it blank keeps the stored one.
    """
    secret = vol.Required if secret_required else vol.Optional
    return vol.Schema(
        {
            vol.Required(
                CONF_CLIENT_ID,
                default=defaults.get(CONF_CLIENT_ID),
            ): selector.TextSelector(
                selector.TextSelectorConfig(type=selector.TextSelectorType.TEXT),
            ),
            secret(CONF_CLIENT_SECRET): selector.TextSelector(
                selector.TextSelectorConfig(type=selector.TextSelectorType.PASSWORD),
            ),
            vol.Optional(
                CONF_SCAN_INTERVAL_CHARGE_POINTS,
                default=defaults.get(
                    CONF_SCAN_INTERVAL_CHARGE_POINTS,
                    DEFAULT_SCAN_INTERVAL_CHARGE_POINTS,
                ),
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=30,
                    max=3600,
                    unit_of_measurement="seconds",
                    mode=selector.NumberSelectorMode.BOX,
                ),
            ),
            vol.Optional(
                CONF_SCAN_INTERVAL_WALLET,
                default=defaults.get(
                    CONF_SCAN_INTERVAL_WALLET,
                    DEFAULT_SCAN_INTERVAL_WALLET,
                ),
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=30,
                    max=7200,
                    unit_of_measurement="seconds",
                    mode=selector.NumberSelectorMode.BOX,
                ),
            ),
            vol.Optional(
                CONF_SCAN_INTERVAL_TRANSACTIONS,
                default=defaults.get(
                    CONF_SCAN_INTERVAL_TRANSACTIONS,
                    DEFAULT_SCAN_INTERVAL_TRANSACTIONS,
                ),
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=30,
                    max=7200,
                    unit_of_measurement="seconds",
                    mode=selector.NumberSelectorMode.BOX,
                ),
            ),
        },
    )


# Scopes the integration cannot work without: the chargers and their
# charges. control-charging only backs the switch and the services, and a
# read-only application is a reasonable choice, so it is not required.
REQUIRED_SCOPES = ("charge-points", "charge-transactions")
ALL_SCOPES = "all"

# Every scope name Monta documents. Scopes reported in some other form
# cannot be judged, and refusing working credentials over them would be
# worse than saying nothing.
KNOWN_SCOPES = {
    ALL_SCOPES,
    "charge-points",
    "charge-transactions",
    "control-charging",
    "wallet-transactions",
}


class MissingScopesError(Exception):
    """The Monta application lacks scopes the integration needs."""

    def __init__(self, missing: list[str]) -> None:
        """Initialize with the scopes that are missing."""
        super().__init__(f"Monta application lacks the scopes {missing}")
        self.missing = missing


async def async_check_credentials(
    hass: HomeAssistant, client_id: str, client_secret: str,
) -> TokenResponse:
    """Request a token with the credentials, raising if Monta refuses them.

    Raises MissingScopesError when the application behind the credentials
    lacks a scope in REQUIRED_SCOPES: Monta would accept the credentials and
    then refuse every update. The scopes only sharpen the error, so if they
    cannot be read the credentials pass on the strength of the token alone.

    The client keeps its tokens in memory only, so the check cannot touch the
    tokens cached for an existing entry, which still belong to its old
    credentials. That also makes Home Assistant's shared HTTP session safe to
    borrow; a session of its own would stay open until Home Assistant stops.
    """
    client = MontaApiClient(
        client_id=client_id,
        client_secret=client_secret,
        session=async_get_clientsession(hass),
    )
    token = await client.async_authenticate()
    try:
        application = await client.async_get_auth_information()
    except MontaApiClientError as exception:
        LOGGER.debug("Could not read the Monta application's scopes: %s", exception)
        return token
    scopes = application.scopes
    if KNOWN_SCOPES.isdisjoint(scopes):
        LOGGER.debug("Monta reported scopes it does not document: %s", scopes)
        return token
    if ALL_SCOPES not in scopes:
        missing = [scope for scope in REQUIRED_SCOPES if scope not in scopes]
        if missing:
            raise MissingScopesError(missing)
    return token


def belongs_to_another_account(
    entry: config_entries.ConfigEntry, user_id: str | None,
) -> bool:
    """Return whether credentials for user_id are for another Monta account.

    An entry added before entries carried a unique id has nothing to compare
    against, and neither do credentials whose token names no user.
    """
    return (
        entry.unique_id is not None
        and user_id is not None
        and user_id != entry.unique_id
    )


def account_unique_id(
    hass: HomeAssistant, entry: config_entries.ConfigEntry, user_id: str | None,
) -> str | None:
    """Return the unique id the entry has once it holds credentials for user_id.

    An entry without one takes the account's, unless another entry holds it
    already: two entries must not share a unique id.
    """
    if entry.unique_id is not None or user_id is None:
        return entry.unique_id
    if hass.config_entries.async_entry_for_domain_unique_id(DOMAIN, user_id):
        return None
    return user_id


class MontaFlowHandler(config_entries.ConfigFlow, domain=DOMAIN):
    """Config flow for Monta."""

    VERSION = 1

    async def async_step_user(
        self,
        user_input: dict | None = None,
    ) -> config_entries.ConfigFlowResult:
        """Handle a flow initialized by the user."""
        _errors = {}
        placeholders = {"applications_url": APPLICATIONS_URL}
        if user_input is not None:
            # Entries added before they carried a unique id can only be
            # recognised by their client id.
            self._async_abort_entries_match(
                {CONF_CLIENT_ID: user_input[CONF_CLIENT_ID]},
            )
            try:
                response = await async_check_credentials(
                    self.hass,
                    user_input[CONF_CLIENT_ID],
                    user_input[CONF_CLIENT_SECRET],
                )
            except MissingScopesError as exception:
                LOGGER.warning(exception)
                _errors["base"] = "missing_scopes"
                placeholders["missing_scopes"] = ", ".join(exception.missing)
            except MontaApiClientAuthenticationError as exception:
                LOGGER.warning(exception)
                _errors["base"] = "auth"
            except MontaApiClientCommunicationError as exception:
                LOGGER.error(exception)
                _errors["base"] = "connection"
            except MontaApiClientError as exception:
                LOGGER.exception(exception)
                _errors["base"] = "unknown"
            else:
                # A second entry for the same account would duplicate every
                # entity, whichever API client it was added with.
                if response.user_id is not None:
                    await self.async_set_unique_id(response.user_id)
                    self._abort_if_unique_id_configured()
                return self.async_create_entry(
                    title=f"Monta account {response.user_id}",
                    data=user_input,
                )

        return self.async_show_form(
            step_id="user",
            # Home Assistant types its forms with probatio; see build_schema.
            data_schema=build_schema(user_input or {}),  # ty: ignore[invalid-argument-type]
            errors=_errors,
            description_placeholders=placeholders,
        )

    async def async_step_reauth(
        self,
        _entry_data: Mapping[str, Any],
    ) -> config_entries.ConfigFlowResult:
        """Handle credentials the API has stopped accepting.

        Reached whenever a coordinator turns a 401 into ConfigEntryAuthFailed,
        which makes Home Assistant start a reauth flow for the entry.
        """
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self,
        user_input: dict | None = None,
    ) -> config_entries.ConfigFlowResult:
        """Ask for working credentials and put them on the existing entry."""
        entry = self._get_reauth_entry()
        _errors = {}
        placeholders = {
            "name": entry.title,
            "applications_url": APPLICATIONS_URL,
        }
        if user_input is not None:
            try:
                response = await async_check_credentials(
                    self.hass,
                    user_input[CONF_CLIENT_ID],
                    user_input[CONF_CLIENT_SECRET],
                )
            except MissingScopesError as exception:
                LOGGER.warning(exception)
                _errors["base"] = "missing_scopes"
                placeholders["missing_scopes"] = ", ".join(exception.missing)
            except MontaApiClientAuthenticationError as exception:
                LOGGER.warning(exception)
                _errors["base"] = "auth"
            except MontaApiClientCommunicationError as exception:
                LOGGER.error(exception)
                _errors["base"] = "connection"
            except MontaApiClientError as exception:
                LOGGER.exception(exception)
                _errors["base"] = "unknown"
            else:
                if belongs_to_another_account(entry, response.user_id):
                    return self.async_abort(reason="wrong_account")
                # Whatever is cached was minted for the old credentials.
                await async_get_token_store(
                    self.hass, entry.entry_id,
                ).async_remove()
                # Reloads even when the credentials came back unchanged,
                # which is the common case: it is usually the cached tokens
                # that went bad, not the client id and secret.
                return self.async_update_reload_and_abort(
                    entry,
                    unique_id=account_unique_id(
                        self.hass, entry, response.user_id,
                    ),
                    data_updates=user_input,
                )

        return self.async_show_form(
            step_id="reauth_confirm",
            # Home Assistant types its forms with probatio; see build_schema.
            data_schema=build_credentials_schema(  # ty: ignore[invalid-argument-type]
                {CONF_CLIENT_ID: entry.data.get(CONF_CLIENT_ID)},
            ),
            errors=_errors,
            description_placeholders=placeholders,
        )

    @staticmethod
    def async_get_options_flow(
        config_entry: config_entries.ConfigEntry,  # noqa: ARG004
    ) -> config_entries.OptionsFlow:
        """Get the options flow for this handler."""
        return MontaOptionsFlowHandler()


class MontaOptionsFlowHandler(config_entries.OptionsFlow):
    """Handle options flow for Monta."""

    async def async_step_init(
        self,
        user_input: dict | None = None,
    ) -> config_entries.ConfigFlowResult:
        """Manage the options."""
        _errors = {}
        placeholders = {"applications_url": APPLICATIONS_URL}
        if user_input is not None:
            client_id = user_input[CONF_CLIENT_ID]
            # The form never shows the stored secret, so a blank one means
            # the user left it alone.
            client_secret: str = user_input.get(
                CONF_CLIENT_SECRET,
            ) or self.config_entry.data.get(CONF_CLIENT_SECRET, "")
            credentials_changed = client_id != self.config_entry.data.get(
                CONF_CLIENT_ID,
            ) or client_secret != self.config_entry.data.get(CONF_CLIENT_SECRET)

            unique_id = self.config_entry.unique_id
            if credentials_changed:
                try:
                    response = await async_check_credentials(
                        self.hass, client_id, client_secret,
                    )
                except MissingScopesError as exception:
                    LOGGER.warning(exception)
                    _errors["base"] = "missing_scopes"
                    placeholders["missing_scopes"] = ", ".join(exception.missing)
                except MontaApiClientAuthenticationError as exception:
                    LOGGER.warning(exception)
                    _errors["base"] = "auth"
                except MontaApiClientCommunicationError as exception:
                    LOGGER.error(exception)
                    _errors["base"] = "connection"
                except MontaApiClientError as exception:
                    LOGGER.exception(exception)
                    _errors["base"] = "unknown"
                else:
                    if belongs_to_another_account(
                        self.config_entry, response.user_id,
                    ):
                        _errors["base"] = "wrong_account"
                    else:
                        unique_id = account_unique_id(
                            self.hass, self.config_entry, response.user_id,
                        )

            if not _errors:
                if credentials_changed:
                    # Drop the cached tokens before the entry reloads with the
                    # new credentials, they belong to the old ones.
                    await async_get_token_store(
                        self.hass, self.config_entry.entry_id,
                    ).async_remove()
                # Data and options are written together, and the reload is
                # asked for here rather than from an update listener: pairing
                # a listener with a flow that reloads is deprecated in Home
                # Assistant, and set the entry up twice. Writing the options
                # now also leaves async_create_entry below nothing to change.
                # The credentials live in the entry's data only.
                options = {
                    key: value
                    for key, value in user_input.items()
                    if key not in (CONF_CLIENT_ID, CONF_CLIENT_SECRET)
                }
                self.hass.config_entries.async_update_entry(
                    self.config_entry,
                    unique_id=unique_id,
                    options=options,
                    data={
                        CONF_CLIENT_ID: client_id,
                        CONF_CLIENT_SECRET: client_secret,
                        CONF_SCAN_INTERVAL_CHARGE_POINTS: user_input.get(
                            CONF_SCAN_INTERVAL_CHARGE_POINTS,
                            DEFAULT_SCAN_INTERVAL_CHARGE_POINTS,
                        ),
                        CONF_SCAN_INTERVAL_WALLET: user_input.get(
                            CONF_SCAN_INTERVAL_WALLET,
                            DEFAULT_SCAN_INTERVAL_WALLET,
                        ),
                        CONF_SCAN_INTERVAL_TRANSACTIONS: user_input.get(
                            CONF_SCAN_INTERVAL_TRANSACTIONS,
                            DEFAULT_SCAN_INTERVAL_TRANSACTIONS,
                        ),
                    },
                )
                self.hass.config_entries.async_schedule_reload(
                    self.config_entry.entry_id,
                )
                return self.async_create_entry(title="", data=options)

        # The client id is shown back as it was typed, since this form
        # re-renders when the check on the credentials fails; the secret is
        # never shown, see build_schema. The intervals are read
        # from what is saved: options first, then the entry's data.
        defaults = {
            CONF_CLIENT_ID: (user_input or {}).get(
                CONF_CLIENT_ID,
                self.config_entry.data.get(CONF_CLIENT_ID),
            ),
            CONF_SCAN_INTERVAL_CHARGE_POINTS: self.config_entry.options.get(
                CONF_SCAN_INTERVAL_CHARGE_POINTS,
                self.config_entry.data.get(
                    CONF_SCAN_INTERVAL_CHARGE_POINTS,
                    DEFAULT_SCAN_INTERVAL_CHARGE_POINTS,
                ),
            ),
            CONF_SCAN_INTERVAL_WALLET: self.config_entry.options.get(
                CONF_SCAN_INTERVAL_WALLET,
                self.config_entry.data.get(
                    CONF_SCAN_INTERVAL_WALLET,
                    DEFAULT_SCAN_INTERVAL_WALLET,
                ),
            ),
            CONF_SCAN_INTERVAL_TRANSACTIONS: self.config_entry.options.get(
                CONF_SCAN_INTERVAL_TRANSACTIONS,
                self.config_entry.data.get(
                    CONF_SCAN_INTERVAL_TRANSACTIONS,
                    DEFAULT_SCAN_INTERVAL_TRANSACTIONS,
                ),
            ),
        }

        return self.async_show_form(
            step_id="init",
            # Home Assistant types its forms with probatio; see build_schema.
            data_schema=build_schema(defaults, secret_required=False),  # ty: ignore[invalid-argument-type]
            errors=_errors,
            description_placeholders=placeholders,
        )
