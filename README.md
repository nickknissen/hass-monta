# Monta

[![GitHub Release][releases-shield]][releases]
[![GitHub Activity][commits-shield]][commits]
[![License][license-shield]](LICENSE)

[![Marketplace][marketplace-badge]][marketplace]
![Project Maintenance][maintenance-shield]

_Integration to integrate with [monta][monta]._

**This integration sets up the following entities.**

Each charger gets its own device with:

Platform | Entity | Description
-- | -- | --
`binary_sensor` | Cable Plugged In | On while a cable is plugged into the charger.
`switch` | Start/Stop | Starts or stops a charge. On while a charge session is open.
`sensor` | Visibility | Whether the charger is public or private.
`sensor` | Type | AC or DC.
`sensor` | State | The charger's state, such as Available or Busy - Charging.
`sensor` | Last Meter Reading | The charger's meter reading as Monta reports it (see [Energy dashboard](#energy-dashboard)).
`sensor` | Meter Reading | The meter reading, including the charge in progress.
`sensor` | Last Charge | The state of the latest charge. Its attributes hold the charge's details.
`sensor` | Last Charge Cost | The cost of the latest charge.
`sensor` | Charge Energy | The energy delivered by the current charge.

The Monta account gets a device with:

Platform | Entity | Description
-- | -- | --
`sensor` | Personal wallet | The wallet balance. The `credit` attribute holds the credit.
`sensor` | Latest wallet transactions | The state of the latest wallet transaction. The `transactions` attribute lists the recent transactions.

The integration also adds the `monta.start_charging` and `monta.stop_charging` services.

### Energy dashboard

Use the **Meter Reading** sensor. It is derived from the charge in progress, so it advances while
the car is charging.

**Last Meter Reading** is the `lastMeterReadingKwh` value exactly as Monta returns it. Monta only
refreshes it once the cable is unplugged, so on the Energy dashboard a whole session shows up as a
single spike at the end.

**Charge Energy** is the energy delivered by the current charge, and resets when a new charge
starts.

## Installation

Monta needs Home Assistant 2026.11 or newer, and is installed from the Marketplace.

[![Open your Home Assistant instance and open this repository in the Marketplace.](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=nickknissen&repository=hass-monta&category=integration)

1. In Home Assistant, go to **Settings** > **Marketplace** and search for "Monta", or select the button above.
2. Open the Monta repository and select **Install**.
3. Check the version and select **Install** again.
4. The Monta setup opens. You don't need to restart Home Assistant.

If you used HACS before, Home Assistant moved Monta to the Marketplace when you upgraded to 2026.11. It keeps working and keeps getting updates. You don't need to reinstall it.

## Configuration is done in the UI

The setup asks for a Client ID and Client Secret from the Monta Public API. Create them in Monta's CPMS at https://portal2.monta.app/applications.

<!---->

## Contributions are welcome!

If you want to contribute to this please read the [Contribution guidelines](CONTRIBUTING.md)

***

[monta]: https://docs.public-api.monta.com
[commits-shield]: https://img.shields.io/github/commit-activity/y/nickknissen/hass-monta.svg?style=for-the-badge
[commits]: https://github.com/nickknissen/hass-monta/commits/main
[marketplace]: https://www.home-assistant.io/integrations/marketplace/
[marketplace-badge]: https://img.shields.io/badge/Home%20Assistant-Marketplace-41BDF5.svg?style=for-the-badge
[license-shield]: https://img.shields.io/github/license/nickknissen/hass-monta.svg?style=for-the-badge
[maintenance-shield]: https://img.shields.io/badge/maintainer-Nick%20Nissen%20%40nickknissen-blue.svg?style=for-the-badge
[releases-shield]: https://img.shields.io/github/release/nickknissen/hass-monta.svg?style=for-the-badge
[releases]: https://github.com/nickknissen/hass-monta/releases
