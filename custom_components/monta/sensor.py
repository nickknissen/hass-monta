"""Sensor platform for monta."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import TYPE_CHECKING, Any

from homeassistant.components.sensor import (
    RestoreSensor,
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import (
    MATCH_ALL,
    UnitOfEnergy,
)
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import (
    ATTRIBUTION,
    DOMAIN,
    ChargerStatus,
)
from .coordinator import (
    MontaChargePointCoordinator,
    MontaTransactionCoordinator,
    MontaWalletCoordinator,
)
from .entity import (
    MontaEntity,
    account_device_info,
    account_unique_id,
    async_track_charge_points,
    charge_point_unique_id,
)

if TYPE_CHECKING:
    from collections.abc import Callable

    from homeassistant.config_entries import ConfigEntry
    from homeassistant.core import HomeAssistant
    from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
    from homeassistant.helpers.typing import StateType
    from monta import ChargePoint, Wallet


@dataclass(frozen=True, kw_only=True)
class MontaSensorEntityDescription(SensorEntityDescription):
    """Describes MontaSensor sensor entity."""

    value_fn: Callable[[Any], StateType]
    extra_state_attributes_fn: Callable[[Any], dict[str, Any] | None] | None
    unit_fn: Callable[[Any], str | None] | None = None


def last_charge_state(data: ChargePoint) -> str | None:
    """Process state for last charge (if available)."""
    return data.charges[0].state if len(data.charges) > 0 else None


def last_charge_cost(data: ChargePoint) -> float | None:
    """Process cost for last charge (if available)."""
    return data.charges[0].cost if data.charges else None


def last_charge_currency(data: ChargePoint) -> str | None:
    """Process currency for last charge (if available)."""
    if data.charges and data.charges[0].currency:
        return data.charges[0].currency.identifier.upper()
    return None


def last_charge_extra_attributes(data: ChargePoint) -> dict[str, Any] | None:
    """Process extra attributes for last charge (if available)."""
    if data.charges:
        # Convert the Charge object back to dict for Home Assistant attributes
        return data.charges[0].to_dict()

    return None


def charge_meter_reading(data: ChargePoint) -> float | None:
    """Process the meter reading, including the charge in progress.

    lastMeterReadingKwh only refreshes once the cable is unplugged, so the
    charges are read too: a charge's start reading plus what it has consumed
    so far, or its end reading once it has one. Every one of these is a
    reading of the same cumulative meter, so the highest is the latest. Taking
    the highest, rather than whichever source the newest charge happens to
    offer, keeps a charge without meter data, or a cycle that came back
    without charges, from dropping the reading back to the stale
    lastMeterReadingKwh.
    """
    readings = [data.last_meter_reading_kwh]
    for charge in data.charges:
        readings.append(charge.end_meter_kwh)
        if charge.start_meter_kwh is not None:
            readings.append(charge.start_meter_kwh + (charge.consumed_kwh or 0))
    known = [reading for reading in readings if reading is not None]
    return max(known) if known else None


def charge_consumed_kwh(data: ChargePoint) -> float | None:
    """Process energy delivered by the newest charge, while it is running."""
    return data.charges[0].consumed_kwh if data.charges else None


def wallet_credit_extra_attribute(data: Wallet) -> dict[str, Any] | None:
    """Process extra attributes for last charge (if available)."""
    if data.balance:
        return {"credit": data.balance.credit}

    return None


CHARGE_POINT_ENTITY_DESCRIPTIONS: tuple[MontaSensorEntityDescription, ...] = (
    MontaSensorEntityDescription(
        key="charger_visibility",
        translation_key="charger_visibility",
        icon="mdi:eye",
        device_class=SensorDeviceClass.ENUM,
        options=["public", "private"],
        value_fn=lambda data: data.visibility,
        extra_state_attributes_fn=None,
    ),
    MontaSensorEntityDescription(
        key="charger_type",
        translation_key="charger_type",
        icon="mdi:current-ac",
        device_class=SensorDeviceClass.ENUM,
        options=["ac", "dc"],
        value_fn=lambda data: data.type,
        extra_state_attributes_fn=None,
    ),
    MontaSensorEntityDescription(
        key="charger_state",
        translation_key="charger_state",
        icon="mdi:state-machine",
        device_class=SensorDeviceClass.ENUM,
        options=[x.value for x in ChargerStatus],
        value_fn=lambda data: data.state,
        extra_state_attributes_fn=None,
    ),
    MontaSensorEntityDescription(
        key="charger_lastMeterReadingKwh",
        translation_key="charger_lastmeterreadingkwh",
        icon="mdi:wallet",
        device_class=SensorDeviceClass.ENERGY,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        state_class=SensorStateClass.TOTAL_INCREASING,
        value_fn=lambda data: data.last_meter_reading_kwh,
        extra_state_attributes_fn=None,
    ),
    MontaSensorEntityDescription(
        key="charge_state",
        translation_key="charge_state",
        icon="mdi:ev-station",
        value_fn=last_charge_state,
        extra_state_attributes_fn=last_charge_extra_attributes,
    ),
    MontaSensorEntityDescription(
        key="charge_cost",
        translation_key="charge_cost",
        icon="mdi:cash",
        device_class=SensorDeviceClass.MONETARY,
        value_fn=last_charge_cost,
        unit_fn=last_charge_currency,
        extra_state_attributes_fn=None,
    ),
    MontaSensorEntityDescription(
        key="charge_meter_reading",
        translation_key="charge_meter_reading",
        icon="mdi:counter",
        device_class=SensorDeviceClass.ENERGY,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        state_class=SensorStateClass.TOTAL_INCREASING,
        suggested_display_precision=3,
        value_fn=charge_meter_reading,
        extra_state_attributes_fn=None,
    ),
    MontaSensorEntityDescription(
        key="charge_energy",
        translation_key="charge_energy",
        icon="mdi:lightning-bolt",
        device_class=SensorDeviceClass.ENERGY,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        state_class=SensorStateClass.TOTAL_INCREASING,
        suggested_display_precision=3,
        value_fn=charge_consumed_kwh,
        extra_state_attributes_fn=None,
    ),
)

WALLET_ENTITY_DESCRIPTIONS: tuple[MontaSensorEntityDescription, ...] = (
    MontaSensorEntityDescription(
        key="wallet_amount",
        translation_key="wallet_amount",
        icon="mdi:wallet",
        device_class=SensorDeviceClass.MONETARY,
        value_fn=lambda data: data.balance.amount if data.balance else None,
        extra_state_attributes_fn=wallet_credit_extra_attribute,
    ),
)

TRANSACTION_ENTITY_DESCRIPTIONS: tuple[MontaSensorEntityDescription, ...] = (
    MontaSensorEntityDescription(
        key="latest_wallet_transactions",
        translation_key="latest_wallet_transactions",
        icon="mdi:wallet-outline",
        value_fn=lambda data: data,
        extra_state_attributes_fn=None,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the sensor platform."""
    coordinators = hass.data[DOMAIN][entry.entry_id]
    charge_point_coordinator = coordinators["charge_point"]
    wallet_coordinator = coordinators["wallet"]
    transaction_coordinator = coordinators["transaction"]

    async_track_charge_points(
        entry,
        charge_point_coordinator,
        async_add_entities,
        lambda charge_point_id: [
            CHARGE_POINT_SENSOR_CLASSES.get(
                description.key, MontaChargePointSensor,
            )(
                charge_point_coordinator,
                entry,
                description,
                charge_point_id,
            )
            for description in CHARGE_POINT_ENTITY_DESCRIPTIONS
        ],
    )

    async_add_entities(
        [
            MontaWalletSensor(wallet_coordinator, entry, description)
            for description in WALLET_ENTITY_DESCRIPTIONS
        ],
    )
    async_add_entities(
        [
            MontaTransactionsSensor(transaction_coordinator, entry, description)
            for description in TRANSACTION_ENTITY_DESCRIPTIONS
        ],
    )


class MontaChargePointSensor(MontaEntity, SensorEntity):
    """monta Sensor class."""

    entity_description: MontaSensorEntityDescription

    def __init__(
        self,
        coordinator: MontaChargePointCoordinator,
        entry: ConfigEntry,
        entity_description: MontaSensorEntityDescription,
        charge_point_id: int,
    ) -> None:
        """Initialize the sensor class."""
        super().__init__(coordinator, charge_point_id)

        self.entity_description = entity_description
        self._attr_unique_id = charge_point_unique_id(
            entry.entry_id, charge_point_id, entity_description.key,
        )

    @property
    def native_unit_of_measurement(self) -> str | None:
        """Return the unit of measurement of the sensor."""
        if self.entity_description.unit_fn:
            if (charge_point := self.charge_point) is None:
                return None
            return self.entity_description.unit_fn(charge_point)
        return self.entity_description.native_unit_of_measurement

    @property
    def native_value(self) -> StateType:
        """Return the state."""
        if (charge_point := self.charge_point) is None:
            return None
        return self.entity_description.value_fn(charge_point)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Return the state attributes."""
        if self.entity_description.extra_state_attributes_fn and (
            charge_point := self.charge_point
        ):
            return self.entity_description.extra_state_attributes_fn(charge_point)
        return None


class MontaMeterSensor(MontaChargePointSensor, RestoreSensor):
    """A cumulative meter reading that never goes down.

    The sensor is total_increasing, and Home Assistant takes any drop in such
    a sensor for a meter reset: it then counts everything after it again, and
    the Energy dashboard overstates what was charged. A lower reading from
    Monta is therefore held at the highest one reported so far, which is also
    restored across restarts, so a stale value after a restart cannot slip in
    a drop either.
    """

    _highest: float | None = None

    async def async_added_to_hass(self) -> None:
        """Restore the highest reading reported before the restart."""
        await super().async_added_to_hass()
        if (last := await self.async_get_last_sensor_data()) is None:
            return
        value = last.native_value
        if not isinstance(value, int | float | str | Decimal):
            return
        try:
            self._highest = float(value)
        except ValueError:
            return

    @property
    def native_value(self) -> StateType:
        """Return the reading, never below one already reported."""
        reading = super().native_value
        if not isinstance(reading, int | float):
            return self._highest
        if self._highest is not None and reading < self._highest:
            return self._highest
        self._highest = float(reading)
        return reading


class MontaLastChargeSensor(MontaChargePointSensor):
    """The newest charge, with the whole charge as attributes.

    The attributes are kept out of the recorder: they change with every
    update of a running charge, and the recorder would store them each time.
    """

    _unrecorded_attributes = frozenset({MATCH_ALL})


class MontaChargeCostSensor(MontaChargePointSensor, RestoreSensor):
    """The cost of the newest charge, in the currency charges are paid in.

    The unit is the newest charge's currency. A charge without one, such as
    one that has only just started, keeps the last currency seen, which is
    also restored across restarts: the sensor is monetary, and Home
    Assistant warns about the statistics of one whose unit changes.
    """

    _currency: str | None = None

    async def async_added_to_hass(self) -> None:
        """Restore the currency reported before the restart."""
        await super().async_added_to_hass()
        if (last := await self.async_get_last_sensor_data()) is not None:
            self._currency = last.native_unit_of_measurement

    @property
    def native_unit_of_measurement(self) -> str | None:
        """Return the newest currency seen."""
        if currency := super().native_unit_of_measurement:
            self._currency = currency
        return self._currency


# The charge point sensors that need more than MontaChargePointSensor, by key.
CHARGE_POINT_SENSOR_CLASSES: dict[str, type[MontaChargePointSensor]] = {
    "charge_state": MontaLastChargeSensor,
    "charge_cost": MontaChargeCostSensor,
    "charge_meter_reading": MontaMeterSensor,
}


class MontaWalletSensor(CoordinatorEntity[MontaWalletCoordinator], SensorEntity):
    """monta Sensor class."""

    _attr_attribution = ATTRIBUTION
    _attr_has_entity_name = True
    entity_description: MontaSensorEntityDescription

    def __init__(
        self,
        coordinator: MontaWalletCoordinator,
        entry: ConfigEntry,
        entity_description: MontaSensorEntityDescription,
    ) -> None:
        """Initialize the sensor class."""
        super().__init__(coordinator)

        self.entity_description = entity_description
        self._attr_unique_id = account_unique_id(
            entry.entry_id, entity_description.key,
        )
        self._attr_device_info = account_device_info(entry)

    @property
    def native_unit_of_measurement(self) -> str | None:
        """Return the unit of measurement of the sensor."""
        if self.coordinator.data and self.coordinator.data.currency:
            return self.coordinator.data.currency.identifier.upper()
        return None

    @property
    def native_value(self) -> StateType:
        """Return the state.

        The wallet is not needed to set up, so it may not have loaded yet.
        """
        if self.coordinator.data is None:
            return None
        return self.entity_description.value_fn(self.coordinator.data)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Return the state attributes."""
        if (
            self.entity_description.extra_state_attributes_fn
            and self.coordinator.data is not None
        ):
            return self.entity_description.extra_state_attributes_fn(
                self.coordinator.data,
            )
        return None


class MontaTransactionsSensor(
    CoordinatorEntity[MontaTransactionCoordinator], SensorEntity,
):
    """The newest wallet transaction, with the latest ones as attributes.

    The transaction list is kept out of the recorder: it holds every
    transaction the API returns, and the recorder would store it on each
    state change.
    """

    _attr_attribution = ATTRIBUTION
    _attr_has_entity_name = True
    _unrecorded_attributes = frozenset({"transactions"})
    entity_description: MontaSensorEntityDescription

    def __init__(
        self,
        coordinator: MontaTransactionCoordinator,
        entry: ConfigEntry,
        entity_description: MontaSensorEntityDescription,
    ) -> None:
        """Initialize the sensor class."""
        super().__init__(coordinator)

        self.entity_description = entity_description
        self._attr_unique_id = account_unique_id(
            entry.entry_id, entity_description.key,
        )
        self._attr_device_info = account_device_info(entry)

    @property
    def native_value(self) -> StateType:
        """Return the state."""
        transactions = self.coordinator.data if self.coordinator.data else []
        if not transactions:
            return None
        return transactions[0].state

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Converts the dates to correct home assistant format."""
        attributes: dict[str, Any] = {}

        if data := self.coordinator.data:
            # Convert WalletTransaction objects to dicts for Home Assistant attributes
            attributes["transactions"] = [tx.to_dict() for tx in data]

        return attributes
