# Monta

[![GitHub Release][releases-shield]][releases]
[![GitHub Activity][commits-shield]][commits]
[![License][license-shield]](LICENSE)

[![hacs][hacsbadge]][hacs]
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


### HACS installation (recommended)

1. Download the integration via HACS
[![Open your Home Assistant instance and open a repository inside the Home Assistant Community Store.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=nickknissen&repository=hass-monta&category=integration)
2. Click download
3. Restart Home Assistant
4. In the HA UI go to "Configuration" -> "Integrations" click "+" and search for "Monta"

### HACS installation (custom repository)
1. Go to HACS in Home Assistant
2. Click on integrations
3. In top right corner, click three dots, click 'Custom repositories'
4. Paste this repository URL (https://github.com/nickknissen/hass-monta/) in repository box
5. Choose integration in category box
6. Click add, wait while repository is added, close window
7. Click the new repository, and click download
8. Restart Home Assistant
9. In the HA UI go to "Configuration" -> "Integrations" click "+" and search for "Monta"



### Manual installation
1. Using your tool of choice open the directory (folder) for your HA configuration (where you find `configuration.yaml`).
1. If you do not have a `custom_components` directory (folder) there, you need to create it.
1. In the `custom_components` directory (folder) create a new folder called `monta`.
1. Download _all_ of the files from the `custom_components/monta/` directory [here](https://github.com/nickknissen/hass-monta/tree/main/custom_components/monta), in this repository.
1. Place the files you downloaded into the new directory (folder) you created.
1. Restart Home Assistant
1. In the HA UI go to "Configuration" -> "Integrations", click "+", and search for "Monta"

## Configuration is done in the UI
👉 Monta Public API is in BETA currently.
In order to obtain client id/Client secret to it, you might have to opt-in to their Beta program. This can be done in your user account settings in the app or in Monta's CPMS.

Client id and secret are obtained from https://portal2.monta.app/applications.

<!---->

## Contributions are welcome!

If you want to contribute to this please read the [Contribution guidelines](CONTRIBUTING.md)

***

[monta]: https://docs.public-api.monta.com
[commits-shield]: https://img.shields.io/github/commit-activity/y/nickknissen/hass-monta.svg?style=for-the-badge
[commits]: https://github.com/nickknissen/hass-monta/commits/main
[hacs]: https://github.com/hacs/integration
[hacsbadge]: https://img.shields.io/badge/HACS-Custom-orange.svg?style=for-the-badge
[license-shield]: https://img.shields.io/github/license/nickknissen/hass-monta.svg?style=for-the-badge
[maintenance-shield]: https://img.shields.io/badge/maintainer-Nick%20Nissen%20%40nickknissen-blue.svg?style=for-the-badge
[releases-shield]: https://img.shields.io/github/release/nickknissen/hass-monta.svg?style=for-the-badge
[releases]: https://github.com/nickknissen/hass-monta/releases
