"""Binary sensor platform for monta."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
    BinarySensorEntityDescription,
)

from .const import DOMAIN
from .entity import MontaEntity, async_track_charge_points, charge_point_unique_id

if TYPE_CHECKING:
    from homeassistant.config_entries import ConfigEntry
    from homeassistant.core import HomeAssistant
    from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

    from .coordinator import MontaChargePointCoordinator

_LOGGER = logging.getLogger(__name__)

ENTITY_DESCRIPTIONS = (
    BinarySensorEntityDescription(
        key="cable_plugged_in",
        translation_key="cable_plugged_in",
        device_class=BinarySensorDeviceClass.PLUG,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_devices: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the binary_sensor platform."""
    coordinator = hass.data[DOMAIN][entry.entry_id]["charge_point"]
    async_track_charge_points(
        entry,
        coordinator,
        async_add_devices,
        lambda charge_point_id: [
            MontaBinarySensor(
                coordinator=coordinator,
                entry=entry,
                entity_description=entity_description,
                charge_point_id=charge_point_id,
            )
            for entity_description in ENTITY_DESCRIPTIONS
        ],
    )


class MontaBinarySensor(MontaEntity, BinarySensorEntity):
    """monta binary_sensor class."""

    def __init__(
        self,
        coordinator: MontaChargePointCoordinator,
        entry: ConfigEntry,
        entity_description: BinarySensorEntityDescription,
        charge_point_id: int,
    ) -> None:
        """Initialize the binary_sensor class."""
        super().__init__(coordinator, charge_point_id)

        self.entity_description = entity_description
        self._attr_unique_id = charge_point_unique_id(
            entry.entry_id, charge_point_id, entity_description.key,
        )

    @property
    def is_on(self) -> bool:
        """Return true if the binary_sensor is on."""
        # Get the attribute by name from the ChargePoint DTO
        return getattr(self.charge_point, self.entity_description.key, False)
