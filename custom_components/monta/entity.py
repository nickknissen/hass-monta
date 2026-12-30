"""MontaEntity class."""

from __future__ import annotations

from typing import TYPE_CHECKING

from homeassistant.core import callback
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import ATTRIBUTION, DOMAIN
from .coordinator import MontaChargePointCoordinator
from .utils import snake_case

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable

    from homeassistant.config_entries import ConfigEntry
    from homeassistant.helpers.entity import Entity
    from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
    from monta.models import ChargePoint


def charge_point_unique_id(entry_id: str, charge_point_id: int, key: str) -> str:
    """Return the unique id of a charge point entity.

    Scoped to the config entry, because the same charger can be visible to
    two Monta accounts and each entry owns its own entities.
    """
    return f"{entry_id}_{charge_point_id}_{snake_case(key)}"


def account_unique_id(entry_id: str, key: str) -> str:
    """Return the unique id of an account wide entity, such as the wallet."""
    return f"{entry_id}_{snake_case(key)}"


def account_device_info(entry: ConfigEntry) -> DeviceInfo:
    """Return the device representing the Monta account behind a config entry.

    The wallet and transaction sensors describe the account rather than any
    single charger, so they hang off this device instead of a charge point.
    """
    return DeviceInfo(
        identifiers={(DOMAIN, f"account_{entry.entry_id}")},
        name=entry.title,
        manufacturer="Monta",
        entry_type=DeviceEntryType.SERVICE,
    )


class MontaEntity(CoordinatorEntity[MontaChargePointCoordinator]):
    """MontaEntity class."""

    _attr_attribution = ATTRIBUTION
    _attr_has_entity_name = True
    charge_point_id: int

    def __init__(
        self, coordinator: MontaChargePointCoordinator, charge_point_id: int,
    ) -> None:
        """Initialize."""
        super().__init__(coordinator)
        self.charge_point_id = charge_point_id

    @property
    def charge_point(self) -> ChargePoint | None:
        """Return the charge point, or None once the account no longer has it."""
        if not self.coordinator.data:
            return None
        return self.coordinator.data.get(self.charge_point_id)

    @property
    def available(self) -> bool:
        """Return False once the charge point is gone from the account.

        The entity is kept rather than removed, because a charger can drop
        out of a single response; the user can delete the device for good.
        """
        return super().available and self.charge_point is not None

    @property
    def device_info(self) -> DeviceInfo:
        """Return device information about this Wallbox device."""
        if (chargepoint := self.charge_point) is None:
            return DeviceInfo(identifiers={(DOMAIN, str(self.charge_point_id))})
        return DeviceInfo(
            identifiers={(DOMAIN, str(self.charge_point_id))},
            name=f"Monta - {chargepoint.name}",
            manufacturer=chargepoint.brand_name,
            model=chargepoint.model_name,
            sw_version=chargepoint.firmware_version,
        )


@callback
def async_track_charge_points(
    entry: ConfigEntry,
    coordinator: MontaChargePointCoordinator,
    async_add_entities: AddConfigEntryEntitiesCallback,
    build: Callable[[int], Iterable[Entity]],
) -> None:
    """Add the entities of every charge point, including ones added later.

    Entities are built for the charge points present now, and again for any
    charge point that appears in a later update, so a charger added to the
    account shows up without reloading the integration.
    """
    known: set[int] = set()

    @callback
    def _async_add_new() -> None:
        new = [
            charge_point_id
            for charge_point_id in coordinator.data or {}
            if charge_point_id not in known
        ]
        if not new:
            return
        known.update(new)
        async_add_entities(
            [entity for charge_point_id in new for entity in build(charge_point_id)],
        )

    _async_add_new()
    entry.async_on_unload(coordinator.async_add_listener(_async_add_new))
