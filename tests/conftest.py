"""Fixtures for the Monta tests."""

from __future__ import annotations

import copy
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any
from unittest.mock import AsyncMock, patch

import pytest
from homeassistant.helpers import entity_registry as er
from monta import MontaApiClientAuthenticationError
from monta.models import (
    Application,
    Charge,
    ChargePoint,
    Currency,
    TokenResponse,
    Wallet,
    WalletTransaction,
)
from pytest_homeassistant.common import MockConfigEntry

from custom_components.monta.const import DOMAIN

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant

CLIENT_ID = "client-id"
CLIENT_SECRET = "client-secret"


class FakeMontaClient:
    """Stands in for MontaApiClient, with its token behaviour.

    Monta hands out access tokens that last an hour and rotates the refresh
    token, so the interesting states are "the cached tokens went stale" and
    "the client id and secret are no longer accepted". They are separate
    switches here because the integration is meant to tell them apart.
    """

    def __init__(self) -> None:
        """Initialize with tokens the API accepts and an empty account."""
        self.tokens_accepted = True
        self.credentials_accepted = True
        self.authenticate_calls = 0
        self.request_calls = 0
        # What the account holds. Tests change these between refreshes.
        self.charge_points: dict[int, ChargePoint] = {}
        self.charges: list[Charge] = []
        # Completed charges Monta still counts as active (completed in the
        # last 15 minutes).
        self.recently_completed: set[int] = set()
        # Each charges request: the charge point asked for, and whether only
        # active charges were.
        self.charges_requests: list[tuple[int | None, bool]] = []
        self.wallet_error: Exception | None = None
        self.command_error: Exception | None = None
        self.transactions: list[WalletTransaction] = []
        self.started: list[int] = []
        self.stopped: list[int] = []

    def expire_tokens(self) -> None:
        """Make the API reject the tokens the client holds."""
        self.tokens_accepted = False

    async def async_authenticate(self) -> None:
        """Mint a token set from the client id and secret."""
        self.authenticate_calls += 1
        if not self.credentials_accepted:
            raise MontaApiClientAuthenticationError("Invalid credentials")
        self.tokens_accepted = True

    def _request(self) -> None:
        self.request_calls += 1
        if not self.tokens_accepted:
            raise MontaApiClientAuthenticationError("Invalid credentials")

    async def async_get_all_charge_points(
        self, per_page: int = 100,  # noqa: ARG002
    ) -> dict[int, Any]:
        """Return the account's charge points, as fresh objects like the API."""
        self._request()
        return copy.deepcopy(self.charge_points)

    async def async_get_charge_point(self, charge_point_id: int) -> ChargePoint:
        """Return one charge point, as a fresh object like the API."""
        self._request()
        return copy.deepcopy(self.charge_points[charge_point_id])

    async def async_get_charges(
        self,
        charge_point_id: int | None = None,
        *,
        active: bool | None = None,
        **_: Any,  # noqa: ANN401
    ) -> list[Charge]:
        """Return the charges, newest first, optionally for one charge point.

        With active, only what Monta would return for it: charges not yet
        completed, plus the completed ones listed in recently_completed.
        """
        self._request()
        self.charges_requests.append((charge_point_id, bool(active)))
        return [
            copy.deepcopy(charge)
            for charge in sorted(self.charges, key=lambda c: c.id, reverse=True)
            if (charge_point_id is None or charge.charge_point_id == charge_point_id)
            and (
                not active
                or charge.state != "completed"
                or charge.id in self.recently_completed
            )
        ]

    async def async_start_charge(self, charge_point_id: int) -> Charge:
        """Start a charge, unless the test made commands fail."""
        self._request()
        if self.command_error is not None:
            raise self.command_error
        self.started.append(charge_point_id)
        return make_charge(999, charge_point_id, "starting")

    async def async_stop_charge(self, charge_id: int) -> Charge:
        """Stop a charge, unless the test made commands fail."""
        self._request()
        if self.command_error is not None:
            raise self.command_error
        self.stopped.append(charge_id)
        return make_charge(charge_id, 0, "stopping")

    async def async_get_personal_wallet(self) -> Any:  # noqa: ANN401
        """Return a wallet, unless the test made the wallet fail."""
        self._request()
        if self.wallet_error is not None:
            raise self.wallet_error
        return Wallet(id=1, owner_type="user", balance=None, currency=None)

    async def async_get_wallet_transactions(self) -> list[WalletTransaction]:
        """Return the wallet's transactions, newest first."""
        self._request()
        return copy.deepcopy(self.transactions)


def make_charge_point(
    charge_point_id: int,
    state: str = "available",
    last_meter_reading_kwh: float | None = None,
) -> ChargePoint:
    """Return a charge point as the API would describe it."""
    now = datetime.now(UTC)
    return ChargePoint(
        id=charge_point_id,
        visibility="private",
        created_at=now,
        updated_at=now,
        location=None,  # type: ignore[arg-type]
        connectors=[],
        name=f"Charger {charge_point_id}",
        state=state,
        last_meter_reading_kwh=last_meter_reading_kwh,
    )


def make_charge(  # noqa: PLR0913
    charge_id: int,
    charge_point_id: int,
    state: str,
    *,
    start_meter_kwh: float | None = None,
    consumed_kwh: float | None = None,
    end_meter_kwh: float | None = None,
    cost: float | None = None,
    currency: str | None = None,
) -> Charge:
    """Return a charge as the API would describe it."""
    return Charge(
        id=charge_id,
        charge_point_id=charge_point_id,
        state=state,
        human_readable_id=str(charge_id),
        start_meter_kwh=start_meter_kwh,
        consumed_kwh=consumed_kwh,
        end_meter_kwh=end_meter_kwh,
        cost=cost,
        currency=(
            Currency(identifier=currency, name=currency, decimals=2)
            if currency
            else None
        ),
    )


def entity_id_for(
    hass: HomeAssistant, platform: str, entry: MockConfigEntry, suffix: str,
) -> str | None:
    """Return the entity id registered under the entry-scoped unique id."""
    return er.async_get(hass).async_get_entity_id(
        platform, DOMAIN, f"{entry.entry_id}_{suffix}",
    )


async def setup_entry(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    """Set up a config entry and wait for it to settle."""
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


async def refresh(
    hass: HomeAssistant, entry: MockConfigEntry, coordinator_name: str = "charge_point",
) -> None:
    """Poll once, as the scheduled update would: the charge points by default."""
    coordinator = hass.data[DOMAIN][entry.entry_id][coordinator_name]
    await coordinator.async_refresh()
    await hass.async_block_till_done()


def token_response() -> TokenResponse:
    """Return the token a successful credential check produces."""
    now = datetime.now(UTC)
    return TokenResponse(
        access_token="access",
        access_token_expiration_date=now + timedelta(hours=1),
        refresh_token="refresh",
        refresh_token_expiration_date=now + timedelta(days=31),
        user_id="user-1",
    )


@pytest.fixture
def config_entry() -> MockConfigEntry:
    """Return a configured Monta account."""
    return MockConfigEntry(
        domain=DOMAIN,
        title="Monta account user-1",
        data={"client_id": CLIENT_ID, "client_secret": CLIENT_SECRET},
    )


@pytest.fixture
def clients() -> list[FakeMontaClient]:
    """Collect every client the integration builds.

    The integration builds exactly one per setup, so the length of this list
    is the number of times the entry has been set up.
    """
    return []


@pytest.fixture
def initial_charge_points() -> dict[int, ChargePoint]:
    """Return the charge points the account holds when it is set up.

    Empty by default, which keeps the platforms out of it; a test module
    overrides this fixture to start with chargers.
    """
    return {}


@pytest.fixture
def mock_client(  # noqa: ANN201
    clients: list[FakeMontaClient],
    initial_charge_points: dict[int, ChargePoint],
):
    """Patch in the fake client and record each one built."""

    def build(**_: Any) -> FakeMontaClient:
        client = FakeMontaClient()
        client.charge_points = copy.deepcopy(initial_charge_points)
        clients.append(client)
        return client

    with patch(
        "custom_components.monta.MontaApiClient", side_effect=build,
    ) as mock:
        yield mock


@pytest.fixture
def mock_credential_check():  # noqa: ANN201
    """Accept whatever credentials a config flow validates.

    The application behind them holds the scopes the integration uses.
    """
    with patch(
        "custom_components.monta.config_flow.MontaApiClient",
    ) as mock:
        mock.return_value.async_authenticate = AsyncMock(
            return_value=token_response(),
        )
        mock.return_value.async_get_auth_information = AsyncMock(
            return_value=application(
                ["charge-points", "charge-transactions", "control-charging"],
            ),
        )
        yield mock


def application(scopes: list[str]) -> Application:
    """Return the Monta application behind the credentials, with its scopes."""
    return Application(
        id=1, name="Home Assistant", client_id=CLIENT_ID, scopes=scopes,
    )
