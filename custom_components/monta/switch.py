"""Switch platform for monta."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from homeassistant.components.switch import (
    SwitchEntity,
    SwitchEntityDescription,
)
from homeassistant.core import callback
from homeassistant.helpers.event import async_call_later

from .const import (
    CHARGER_SESSION_OPEN_STATES,
    CHARGER_UNREACHABLE_STATES,
    DOMAIN,
)
from .coordinator import COMMAND_CONFIRM_DELAY
from .entity import MontaEntity, async_track_charge_points, charge_point_unique_id

if TYPE_CHECKING:
    from datetime import datetime

    from homeassistant.config_entries import ConfigEntry
    from homeassistant.core import CALLBACK_TYPE, HomeAssistant
    from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

    from .coordinator import MontaChargePointCoordinator

ENTITY_DESCRIPTIONS = (
    SwitchEntityDescription(
        key="charger",
        translation_key="charger",
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the switch platform."""
    coordinator = hass.data[DOMAIN][entry.entry_id]["charge_point"]
    async_track_charge_points(
        entry,
        coordinator,
        async_add_entities,
        lambda charge_point_id: [
            MontaSwitch(coordinator, entry, description, charge_point_id)
            for description in ENTITY_DESCRIPTIONS
        ],
    )


class MontaSwitch(MontaEntity, SwitchEntity):
    """Monta switch class for controlling charge point charging."""

    _local_state: bool | None

    def __init__(
        self,
        coordinator: MontaChargePointCoordinator,
        entry: ConfigEntry,
        entity_description: SwitchEntityDescription,
        charge_point_id: int,
    ) -> None:
        """Initialize the switch class."""
        super().__init__(coordinator, charge_point_id)
        self.entity_description = entity_description
        self._attr_unique_id = charge_point_unique_id(
            entry.entry_id, charge_point_id, entity_description.key,
        )
        self._local_state = None
        self._cancel_confirm: CALLBACK_TYPE | None = None

    async def async_will_remove_from_hass(self) -> None:
        """Drop a pending confirmation along with the entity."""
        self._cancel_pending_confirm()
        await super().async_will_remove_from_hass()

    @callback
    def _handle_coordinator_update(self) -> None:
        """Show Monta's state, unless a command is still being confirmed."""
        if self._cancel_confirm is None:
            self._local_state = None
        self.async_write_ha_state()

    @property
    def available(self) -> bool:
        """Return the availability of the switch."""
        charge_point = self.charge_point
        return (
            super().available
            and charge_point is not None
            and charge_point.state not in CHARGER_UNREACHABLE_STATES
        )

    @property
    def is_on(self) -> bool:
        """Return whether the charge point has a charge session open."""
        if self._local_state is not None:
            return self._local_state
        charge_point = self.charge_point
        return (
            charge_point is not None
            and charge_point.state in CHARGER_SESSION_OPEN_STATES
        )

    async def async_turn_on(self, **_: Any) -> None:  # noqa: ANN401
        """Start charger."""
        await self.coordinator.async_start_charge(self.charge_point_id)
        self._async_expect(state=True)

    async def async_turn_off(self, **_: Any) -> None:  # noqa: ANN401
        """Stop charger."""
        await self.coordinator.async_stop_charge(self.charge_point_id)
        self._async_expect(state=False)

    @callback
    def _async_expect(self, *, state: bool) -> None:
        """Show the commanded state until Monta has had time to report it.

        A poll landing right after the command would still carry the state
        from before it and flip the switch back. Once the window closes the
        charge points are refreshed, so the switch shows the real outcome
        within seconds rather than at the next scheduled poll.
        """
        self._cancel_pending_confirm()
        self._local_state = state
        self._cancel_confirm = async_call_later(
            self.hass, COMMAND_CONFIRM_DELAY, self._async_confirm,
        )
        self.async_write_ha_state()

    async def _async_confirm(self, _now: datetime) -> None:
        """Hand the switch back to Monta's state, freshly fetched."""
        self._cancel_confirm = None
        self._local_state = None
        await self.coordinator.async_request_refresh()
        # A refresh that is debounced or fails still leaves the switch on
        # Monta's last known state rather than on the commanded one.
        self.async_write_ha_state()

    @callback
    def _cancel_pending_confirm(self) -> None:
        if self._cancel_confirm is not None:
            self._cancel_confirm()
            self._cancel_confirm = None
