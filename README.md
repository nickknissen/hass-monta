# Monta

<!-- ha-marketplace:exclude-start -->
[![GitHub Release][releases-shield]][releases]
[![Home Assistant 2026.11+][ha-version-shield]][marketplace]
[![Marketplace][marketplace-shield]][marketplace]
[![License][license-shield]](LICENSE)
<!-- ha-marketplace:exclude-end -->

Monitor and control your [Monta](https://monta.com) EV chargers from Home Assistant: see each
charger's state, start and stop charging, track the energy you charge on the Energy dashboard,
and follow your Monta wallet.

## Features

- **Start and stop charging** with a switch per charger, or with actions in your automations.
- **Charger status**: state, whether a cable is plugged in, AC or DC, public or private.
- **Charging data**: the latest charge, its cost, the energy it delivered, and a meter reading
  for the Energy dashboard.
- **Wallet**: your Monta wallet balance and recent transactions.
- **Several accounts**: add one entry per Monta account. Chargers added to an account show up
  without a restart.

## Requirements

- Home Assistant 2026.11 or newer.
- A Monta account with your chargers on it.
- A Client ID and Client Secret for the [Monta Public API][monta-api]. Create them in Monta's
  CPMS at <https://portal2.monta.app/applications>.

## Known limitations

- **Monta is polled.** Home Assistant asks Monta for news every 2 minutes for chargers and every
  10 minutes for the wallet, so a change in the Monta app can take that long to show up. You can
  change the intervals in the options.
- **Monta allows about 10 requests a minute.** Each charger update uses two requests, however many
  chargers you have. With very short intervals Monta refuses requests, and the entities don't
  update until it accepts them again.
- **Last Meter Reading updates only when the cable is unplugged.** Use **Meter Reading** for the
  Energy dashboard instead; see [Energy dashboard](#energy-dashboard).
- **You only see the chargers on the account** the Client ID and Client Secret belong to.

<!-- ha-marketplace:exclude-start -->
## Installation

[![Open your Home Assistant instance and open this repository in the Marketplace.][marketplace-button]][marketplace-link]

1. In Home Assistant, go to **Settings** > **Marketplace** and search for "Monta", or select the
   button above.
2. Select **Install**, check the version, and select **Install** again.
3. The Monta setup opens. You don't need to restart Home Assistant.

If you used HACS before, Home Assistant moved Monta to the Marketplace when you upgraded to
2026.11. It keeps working and keeps getting updates. You don't need to reinstall it.
<!-- ha-marketplace:exclude-end -->

## Configuration

[![Open your Home Assistant instance and start setting up Monta.][config-flow-button]][config-flow-link]

The setup asks for:

- **Client ID** and **Client Secret**: the API credentials you created in Monta's CPMS.

Each Monta account is added once. To change things later, go to **Settings** > **Devices &
services** > **Monta** and select **Configure**:

| Option | Default | What it does |
| -- | -- | -- |
| Client ID, Client Secret | | Change the credentials. Leave the secret blank to keep the current one. The new credentials must belong to the same Monta account. |
| Charge Points Scan Interval | 120 seconds | How often chargers and charges are fetched. |
| Wallet Scan Interval | 600 seconds | How often the wallet balance is fetched. |
| Transactions Scan Interval | 600 seconds | How often wallet transactions are fetched. |

If Monta stops accepting the credentials, Home Assistant asks you to enter new ones.

## Entities

Each charger gets its own device:

| Entity | Type | What it shows |
| -- | -- | -- |
| Start/Stop | Switch | On while a charge session is open. Turn it on or off to start or stop charging. |
| Cable Plugged In | Binary sensor | On while a cable is plugged into the charger. |
| State | Sensor | The charger's state; see the values below. |
| Type | Sensor | AC or DC. |
| Visibility | Sensor | Public or private. |
| Last Charge | Sensor | The state of the latest charge. Its attributes hold the charge's details; they are not kept in history. |
| Last Charge Cost | Sensor | The cost of the latest charge, in its currency. A charge without a currency yet keeps the previous one. |
| Charge Energy | Sensor (kWh) | The energy delivered by the current charge. |
| Meter Reading | Sensor (kWh) | The charger's meter, including the charge in progress. |
| Last Meter Reading | Sensor (kWh) | The meter as Monta last reported it. |

Your Monta account gets a device too:

| Entity | Type | What it shows |
| -- | -- | -- |
| Personal wallet | Sensor | The wallet balance. The `credit` attribute holds the credit. |
| Latest wallet transactions | Sensor | The state of the latest transaction. The `transactions` attribute lists recent transactions; it is not kept in history. |

For automations, these are the values of the **State** sensor:

```text
available, busy, busy-blocked, busy-charging, busy-non-charging, busy-non-released,
busy-reserved, busy-scheduled, error, disconnected, passive, other
```

And of the **Last Charge** sensor:

```text
reserved, starting, charging, stopping, paused, scheduled, stopped, completed
```

## Actions

| Action | What it does |
| -- | -- |
| `monta.start_charging` | Starts a charge on a charger. |
| `monta.stop_charging` | Stops the charge in progress on a charger. |

Pick the charger from the list, or pass its numeric Monta charge point ID:

```yaml
action: monta.start_charging
data:
  charge_point_id: 12345
```

The Start/Stop switch and these actions refuse to start a charge when:

- **A charge session is already open.** This includes a paused session, and one where the car is
  full: Monta reports both as **busy-non-charging**. Stop the session first.
- **Monta can't reach the charger.** Its state is **disconnected** or **error**.

After a start or stop, the switch shows the new state right away. About 15 seconds later the
charger is fetched again, so the switch shows what Monta actually did.

## Energy dashboard

Use the **Meter Reading** sensor. It includes the charge in progress, so it advances while the
car is charging.

**Last Meter Reading** is the `lastMeterReadingKwh` value exactly as Monta returns it. Monta only
refreshes it once the cable is unplugged, so on the Energy dashboard a whole session shows up as a
single spike at the end.

**Charge Energy** is the energy delivered by the current charge, and resets when a new charge
starts.

## Example automations

Replace the entity IDs with your own. Find them under **Settings** > **Devices & services** >
**Monta**.

Get a notification when a charge completes:

```yaml
alias: Car finished charging
triggers:
  - trigger: state
    entity_id: sensor.monta_charger_last_charge
    to: completed
actions:
  - action: notify.mobile_app_your_phone
    data:
      message: "Charging done: {{ states('sensor.monta_charger_charge_energy') }} kWh"
```

Start charging at night if the car is plugged in:

```yaml
alias: Charge at night
triggers:
  - trigger: time
    at: "01:00:00"
conditions:
  - condition: state
    entity_id: binary_sensor.monta_charger_cable_plugged_in
    state: "on"
  - condition: state
    entity_id: switch.monta_charger_start_stop
    state: "off"
actions:
  - action: switch.turn_on
    target:
      entity_id: switch.monta_charger_start_stop
```

## Troubleshooting

First check the Monta app: if it doesn't show the charger or the charge, Home Assistant won't
either.

To collect debug logs:

1. Go to **Settings** > **Devices & services** > **Monta** and select **Enable debug logging**.
2. Reproduce the problem.
3. Select **Disable debug logging**. Home Assistant downloads the log.
4. Check the log for anything private before you attach it to an [issue][issues].

To log from startup, add this to `configuration.yaml` and restart:

```yaml
logger:
  logs:
    custom_components.monta: debug
    monta: debug
```

## Removal

1. Go to **Settings** > **Devices & services** > **Monta**, open the three-dot menu of each entry,
   and select **Delete**.
2. Uninstall Monta in **Settings** > **Marketplace**.

## Contributing

Bug reports, ideas and pull requests are welcome; see the [contribution guidelines](CONTRIBUTING.md).
Translations live in [`custom_components/monta/translations`](custom_components/monta/translations).
Danish and Portuguese are there, and more languages are welcome.

## Disclaimer

This is a community project. It is not made, endorsed or supported by Monta or by the Home
Assistant project, and it comes as-is, without warranty.

[config-flow-button]: https://my.home-assistant.io/badges/config_flow_start.svg
[config-flow-link]: https://my.home-assistant.io/redirect/config_flow_start/?domain=monta
[ha-version-shield]: https://img.shields.io/badge/Home%20Assistant-2026.11%2B-41BDF5.svg?style=for-the-badge
[issues]: https://github.com/nickknissen/hass-monta/issues
[license-shield]: https://img.shields.io/github/license/nickknissen/hass-monta.svg?style=for-the-badge
[marketplace]: https://www.home-assistant.io/integrations/marketplace/
[marketplace-button]: https://my.home-assistant.io/badges/marketplace_repository.svg
[marketplace-link]: https://my.home-assistant.io/redirect/marketplace_repository/?owner=nickknissen&repository=hass-monta&category=integration
[marketplace-shield]: https://img.shields.io/badge/Marketplace-Default-41BDF5.svg?style=for-the-badge
[monta-api]: https://docs.public-api.monta.com
[releases-shield]: https://img.shields.io/github/release/nickknissen/hass-monta.svg?style=for-the-badge
[releases]: https://github.com/nickknissen/hass-monta/releases
