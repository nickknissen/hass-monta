"""DataUpdateCoordinator for monta."""

from __future__ import annotations

import asyncio
from datetime import timedelta
from functools import partial
from typing import TYPE_CHECKING, Any, TypeVar

from homeassistant.core import callback
from homeassistant.exceptions import ConfigEntryAuthFailed, HomeAssistantError
from homeassistant.helpers.event import async_call_later
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util
from monta import (
    MontaApiClient,
    MontaApiClientAuthenticationError,
    MontaApiClientError,
    MontaApiClientRateLimitError,
)
from monta.models import Charge, ChargePoint, ChargeState, Wallet, WalletTransaction

from .const import (
    CHARGER_SESSION_OPEN_STATES,
    CHARGER_UNREACHABLE_STATES,
    DOMAIN,
    LOGGER,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Coroutine
    from datetime import datetime

    from homeassistant.config_entries import ConfigEntry
    from homeassistant.core import CALLBACK_TYPE, HomeAssistant

# Most charges fetched per update cycle, across all charge points.
CHARGES_PER_UPDATE = 100

# Most charges kept per charge point between cycles, newest first.
CHARGES_KEPT_PER_CHARGE_POINT = 10

# Monta's active filter returns the charges still in progress plus those
# completed within this window. The integration asks for only those while the
# last complete fetch is recent enough for nothing to have slipped past the
# window, with margin for slow requests and clock skew; otherwise it fetches
# the latest charges whatever their state.
ACTIVE_CHARGES_MAX_GAP = timedelta(minutes=10)

# States in which a charge record no longer changes server-side. Any state
# change after these comes from a new charge, which by having a newer id is
# guaranteed to appear in the bulk batch.
CHARGE_TERMINAL_STATES = {ChargeState.STOPPED.value, ChargeState.COMPLETED.value}

# How long Monta takes to report a charge that was just started or stopped.
COMMAND_CONFIRM_DELAY = timedelta(seconds=15)

_DataT = TypeVar("_DataT")
_T = TypeVar("_T")


def _merge_charges(fetched: list[Charge], known: list[Charge]) -> list[Charge]:
    """Combine freshly fetched charges with those already known.

    The fetched record wins for a charge in both, since it is the current
    one. Monta numbers charges in the order they were created, so sorting by
    id puts the newest first, as the API does.
    """
    merged = {charge.id: charge for charge in known}
    merged.update((charge.id, charge) for charge in fetched)
    newest_first = sorted(merged.values(), key=lambda c: c.id, reverse=True)
    return newest_first[:CHARGES_KEPT_PER_CHARGE_POINT]


def _rate_limit_message(exception: MontaApiClientRateLimitError) -> str:
    """Build an UpdateFailed message for a rate-limited request."""
    if exception.retry_after is not None:
        return (
            "Monta API rate limit hit, API asks to retry after "
            f"{exception.retry_after}s; retrying on the next scheduled update"
        )
    return "Monta API rate limit hit; retrying on the next scheduled update"


class MontaAuthGuard:
    """Replaces rejected tokens using the credentials already configured.

    Monta access tokens live for an hour and refresh tokens rotate, so a 401
    almost always means the cached tokens went stale rather than that the
    client id and secret stopped working: those are long lived and the user
    never has to touch them. Minting a new token set from the stored
    credentials therefore settles nearly every authentication failure without
    involving the user at all.

    One guard is shared by the coordinators of a config entry, because they
    share the client and its tokens. Without that, a single expiry would have
    all three of them minting tokens at once and invalidating each other's.
    """

    def __init__(self, client: MontaApiClient) -> None:
        """Initialize."""
        self._client = client
        self._lock = asyncio.Lock()
        self._generation = 0

    @property
    def generation(self) -> int:
        """Return a counter identifying the current set of tokens."""
        return self._generation

    async def async_reauthenticate(self, generation: int) -> None:
        """Mint a new token set, unless another caller just did so.

        Pass the generation read before the failing request: if it no longer
        matches, the tokens that request failed with have already been
        replaced and retrying is enough.
        """
        async with self._lock:
            if generation != self._generation:
                return
            await self._client.async_authenticate()
            self._generation += 1


class MontaCoordinator(DataUpdateCoordinator[_DataT]):
    """Shared API error handling for the Monta coordinators."""

    config_entry: ConfigEntry

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        client: MontaApiClient,
        auth: MontaAuthGuard,
        name: str,
        scan_interval: int,
    ) -> None:
        """Initialize."""
        self.client = client
        self._auth = auth
        super().__init__(
            hass=hass,
            logger=LOGGER,
            name=name,
            config_entry=entry,
            update_interval=timedelta(seconds=scan_interval),
        )

    async def _async_call_api(
        self,
        action: Callable[[], Coroutine[Any, Any, _T]],
    ) -> _T:
        """Run an API call, translating the library's errors for the caller.

        A rejected token is re-minted from the configured credentials and the
        call retried once, so only credentials the API itself refuses reach
        ConfigEntryAuthFailed and ask the user to reauthenticate.

        The action can be run twice, so it has to be safe to repeat.
        """
        generation = self._auth.generation
        try:
            try:
                return await action()
            except MontaApiClientAuthenticationError:
                LOGGER.debug(
                    "%s: Monta rejected the access token, re-authenticating "
                    "with the configured credentials",
                    self.name,
                )
                await self._auth.async_reauthenticate(generation)
                return await action()
        except MontaApiClientAuthenticationError as exception:
            # Raised by the re-authentication or by the retry after it: the
            # client id and secret themselves are no longer accepted, which
            # only the user can put right.
            raise ConfigEntryAuthFailed(exception) from exception
        except MontaApiClientRateLimitError as exception:
            raise UpdateFailed(_rate_limit_message(exception)) from exception
        except MontaApiClientError as exception:
            raise UpdateFailed(exception) from exception


class MontaChargePointCoordinator(MontaCoordinator[dict[int, ChargePoint]]):
    """Coordinator for charge point data."""

    data: dict[int, ChargePoint]

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        client: MontaApiClient,
        auth: MontaAuthGuard,
        scan_interval: int,
    ) -> None:
        """Initialize."""
        self._backfilled_charge_points: set[int] = set()
        self._last_charges_fetch: datetime | None = None
        self._cancel_confirm_refresh: CALLBACK_TYPE | None = None
        self._unconfirmed_stops: set[int] = set()
        super().__init__(
            hass=hass,
            entry=entry,
            client=client,
            auth=auth,
            name=f"{DOMAIN}_charge_points",
            scan_interval=scan_interval,
        )

    async def _async_update_data(self) -> dict[int, ChargePoint]:
        """Update charge point data via library."""
        charge_points = await self._async_call_api(self._async_fetch_charge_points)
        self._unconfirmed_stops = {
            charge_point_id
            for charge_point_id in self._unconfirmed_stops
            if (charge_point := charge_points.get(charge_point_id)) is not None
            and charge_point.state in CHARGER_SESSION_OPEN_STATES
        }
        return charge_points

    async def _async_fetch_charge_points(self) -> dict[int, ChargePoint]:
        """Fetch every charge point together with its charges.

        Uses two requests per cycle regardless of charger count: one
        paginated charge-point fetch and one bulk charges fetch, so accounts
        with many chargers stay under Monta's ~10 requests/minute limit.

        The bulk fetch asks only for active charges (in progress, or
        completed in the last 15 minutes) while the previous complete fetch
        is recent enough that no charge can have started and finished
        unseen in between; the first cycle and any after a long gap fetch the
        latest charges instead. Either way the batch is merged into the
        charges already known, so a charger keeps its history and its newest
        charge even when the batch holds only an older, still open one.

        Chargers absent from the bulk batch get a targeted fetch when their
        data can't be derived from it: once ever for chargers never seen
        with a charge, and every cycle while their latest known charge is
        still active (its record mutates server-side). A retained terminal
        charge never goes stale, since any state change comes from a newer
        charge that is guaranteed to appear in the batch.
        """
        started = dt_util.utcnow()
        charge_points = await self.client.async_get_all_charge_points()
        active_only = (
            self._last_charges_fetch is not None
            and started - self._last_charges_fetch <= ACTIVE_CHARGES_MAX_GAP
        )
        charges = await self.client.async_get_charges(
            per_page=CHARGES_PER_UPDATE,
            active=active_only or None,
        )

        charges_by_charge_point: dict[int, list[Charge]] = {}
        for charge in charges:
            charges_by_charge_point.setdefault(
                charge.charge_point_id, [],
            ).append(charge)

        needs_fetch: list[int] = []
        for charge_point_id, charge_point in charge_points.items():
            if charge_point_id in charges_by_charge_point:
                charge_point.charges = _merge_charges(
                    charges_by_charge_point[charge_point_id],
                    self._previous_charges(charge_point_id),
                )
                continue
            previous_charges = self._previous_charges(charge_point_id)
            if previous_charges:
                # Keep the previous cycle's charges instead of going empty;
                # also serves as the fallback if the fetch below rate-limits.
                charge_point.charges = previous_charges
                if previous_charges[0].state not in CHARGE_TERMINAL_STATES:
                    # Still active: the record mutates, so refetch it.
                    needs_fetch.append(charge_point_id)
            elif charge_point_id not in self._backfilled_charge_points:
                needs_fetch.append(charge_point_id)

        backfilled: set[int] = set()
        for charge_point_id in needs_fetch:
            try:
                fetched = await self.client.async_get_charges(charge_point_id)
            except MontaApiClientRateLimitError:
                # Keep the bulk data already gathered; chargers not yet
                # fetched stay pending and are retried next cycle.
                LOGGER.warning(
                    "Rate limited while fetching charges for charge point "
                    "%s; retrying on the next scheduled update",
                    charge_point_id,
                )
                break
            backfilled.add(charge_point_id)
            charge_points[charge_point_id].charges = fetched

        # Recorded only once the whole fetch has come through, because a
        # rejected token sends this method back to the top: a charger marked
        # on the abandoned attempt would be taken for done on the retry and
        # keep the empty charges it was left with, for good.
        self._backfilled_charge_points |= backfilled
        self._last_charges_fetch = started

        return charge_points

    def _previous_charges(self, charge_point_id: int) -> list[Charge]:
        """Return the charges fetched for a charge point in earlier cycles."""
        if self.data and charge_point_id in self.data:
            return self.data[charge_point_id].charges
        return []

    async def _async_call_action(
        self,
        action: Callable[[], Coroutine[Any, Any, _T]],
    ) -> _T:
        """Run an API call on behalf of a user action, such as a switch.

        UpdateFailed and ConfigEntryAuthFailed only mean something to Home
        Assistant inside a coordinator refresh; raised from an action they
        surface as an unexplained error and never start reauthentication.
        Actions therefore get a HomeAssistantError carrying the reason, and
        refused credentials start the reauth flow here.
        """
        try:
            return await self._async_call_api(action)
        except ConfigEntryAuthFailed as exception:
            self.config_entry.async_start_reauth(self.hass)
            msg = "Monta no longer accepts the configured credentials"
            raise HomeAssistantError(msg) from exception
        except UpdateFailed as exception:
            raise HomeAssistantError(str(exception)) from exception

    @callback
    def async_schedule_confirm_refresh(self) -> None:
        """Refresh once Monta has had time to report a start or stop.

        Refreshing straight after the command would mostly fetch the state
        from before it, and the next scheduled poll can be minutes away.
        """
        if self._cancel_confirm_refresh is not None:
            self._cancel_confirm_refresh()

        async def _async_refresh(_now: datetime) -> None:
            self._cancel_confirm_refresh = None
            await self.async_request_refresh()

        self._cancel_confirm_refresh = async_call_later(
            self.hass, COMMAND_CONFIRM_DELAY, _async_refresh,
        )

    @callback
    def async_cancel_confirm_refresh(self) -> None:
        """Drop a pending confirmation refresh, as on unload."""
        if self._cancel_confirm_refresh is not None:
            self._cancel_confirm_refresh()
            self._cancel_confirm_refresh = None

    def charge_point_state(self, charge_point_id: int) -> str | None:
        """Return the last known state of a charge point."""
        if not self.data or charge_point_id not in self.data:
            msg = f"Charge point {charge_point_id} not found"
            raise HomeAssistantError(msg)
        return self.data[charge_point_id].state

    async def async_start_charge(self, charge_point_id: int) -> Charge:
        """Start a charge, unless the charge point cannot take one."""
        state: str | None = self.charge_point_state(charge_point_id)
        if (
            state in CHARGER_SESSION_OPEN_STATES
            and charge_point_id in self._unconfirmed_stops
        ):
            # A stop was sent and no poll has seen it settle yet; ask Monta
            # for this charger's current state rather than refusing on a
            # stale cache or blindly sending a start that would 412.
            charge_point = await self._async_call_action(
                partial(self.client.async_get_charge_point, charge_point_id),
            )
            state = charge_point.state
        if state in CHARGER_SESSION_OPEN_STATES:
            msg = (
                f"Cannot start charging: charge point {charge_point_id} "
                f"already has a charge session ({state})"
            )
            raise HomeAssistantError(msg)
        if state in CHARGER_UNREACHABLE_STATES:
            msg = (
                f"Cannot start charging: charge point {charge_point_id} "
                f"is {state}"
            )
            raise HomeAssistantError(msg)
        charge = await self._async_call_action(
            partial(self.client.async_start_charge, charge_point_id),
        )
        self._unconfirmed_stops.discard(charge_point_id)
        return charge

    async def async_stop_charge(self, charge_point_id: int) -> Charge:
        """Stop the charge the charge point has open."""
        self.charge_point_state(charge_point_id)
        charge = await self._async_call_action(
            partial(self._async_stop_open_charge, charge_point_id),
        )
        self._unconfirmed_stops.add(charge_point_id)
        return charge

    async def _async_stop_open_charge(self, charge_point_id: int) -> Charge:
        """Stop the newest charge that has not finished yet.

        The newest charge is not necessarily open: once a session ends it
        stays the newest until the next one starts, and asking Monta to stop
        it again only earns an error.
        """
        charges = await self.client.async_get_charges(charge_point_id)
        open_charge = next(
            (
                charge
                for charge in charges
                if charge.state not in CHARGE_TERMINAL_STATES
            ),
            None,
        )
        if open_charge is None:
            msg = (
                f"Cannot stop charging: charge point {charge_point_id} "
                "has no open charge"
            )
            raise HomeAssistantError(msg)
        return await self.client.async_stop_charge(open_charge.id)


class MontaWalletCoordinator(MontaCoordinator[Wallet]):
    """Coordinator for wallet data."""

    data: Wallet

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        client: MontaApiClient,
        auth: MontaAuthGuard,
        scan_interval: int,
    ) -> None:
        """Initialize."""
        super().__init__(
            hass=hass,
            entry=entry,
            client=client,
            auth=auth,
            name=f"{DOMAIN}_wallet",
            scan_interval=scan_interval,
        )

    async def _async_update_data(self) -> Wallet:
        """Update wallet data via library."""
        return await self._async_call_api(self.client.async_get_personal_wallet)


class MontaTransactionCoordinator(MontaCoordinator[list[WalletTransaction]]):
    """Coordinator for transaction data."""

    data: list[WalletTransaction]

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        client: MontaApiClient,
        auth: MontaAuthGuard,
        scan_interval: int,
    ) -> None:
        """Initialize."""
        super().__init__(
            hass=hass,
            entry=entry,
            client=client,
            auth=auth,
            name=f"{DOMAIN}_transactions",
            scan_interval=scan_interval,
        )

    async def _async_update_data(self) -> list[WalletTransaction]:
        """Update transaction data via library."""
        return await self._async_call_api(self.client.async_get_wallet_transactions)
