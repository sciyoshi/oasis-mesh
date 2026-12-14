# Oasis Mesh for Home Assistant

An unofficial Home Assistant integration for Mixtiles Oasis lights. It discovers your lights through your Oasis account and controls them over Bluetooth Mesh. Supported lights expose power, brightness and white temperature from 2000 to 4000 K.

**Setup requires internet access.** Once configured, Home Assistant can restart and control lights over Bluetooth while offline. The optional Wi-Fi fallback uses Oasis's RainMaker cloud and requires internet access.

## Documentation

The source repository includes three guides in `docs/`.

- [How the integration works](docs/README.md) follows a light from account discovery to command delivery and state updates.
- [Protocol reference](docs/protocol.md) covers Bluetooth Mesh, the RainMaker API and a worked brightness and white temperature example.
- [Research and validation](docs/research.md) describes the hardware tests, upstream projects and remaining unknowns.

## Installation

1. Copy `custom_components/oasis_mesh` into the `custom_components` directory alongside your Home Assistant `configuration.yaml`. If you have a release ZIP, extract it into the Home Assistant configuration directory instead. Check that the file `custom_components/oasis_mesh/manifest.json` exists.
2. Restart Home Assistant. For local control, configure Bluetooth with a local adapter or a connectable Bluetooth proxy in range of a provisioned Oasis light.
3. Open **Settings → Devices & services → Add integration → Oasis Mesh**. Sign in with your Oasis email and password. Select a home if prompted.
4. Check the individual lights and their suggested areas. To operate a room as a unit, create a Home Assistant light group.

Use **Reconfigure** to refresh the inventory after adding, removing or moving lights in Oasis. Review any custom entity names and areas after a move.

This version supports existing Mesh homes with one network key and one application key. It does not provision lights or support social-login-only accounts. The [Oasis Lights for Mac](https://github.com/malpern/oasis-lights-mac) companion integration also uses the `oasis_mesh` domain. Only one can be installed at a time.

## Command delivery

Choose **Configure** on the integration entry to change the delivery policy.

| Policy | Behavior |
| --- | --- |
| Bluetooth first, cloud on link failure (default) | Try Bluetooth Mesh. Use RainMaker if no proxy is available or connecting, authenticating or writing fails. |
| Bluetooth only | Disable cloud polling and cloud commands. Wi-Fi-only lights become unavailable. |
| Bluetooth first, also send to the cloud | Send each setting through RainMaker as well. Useful when Bluetooth delivery is intermittent. |

Bluetooth writes are unacknowledged. If a proxy accepts a command and the lamp misses it, the default policy cannot detect the loss. Home Assistant shows the requested state until it gets an updated report. Cloud-enabled modes poll every 45 seconds and ignore reports for 20 seconds after a command.

The `last_transport` attribute shows how a command was sent. The `mesh_mapped` and `wifi_mapped` attributes describe the saved device mappings. A missing or ambiguous Wi-Fi mapping disables cloud commands for that light.

## Privacy and reliability

Home Assistant stores your email, a refresh token, Mesh network and application keys, and device mappings in its config entry. The integration does not save your password. Protect the Home Assistant configuration and backups.

Preserve `.storage/oasis_mesh_sequences.sqlite`. The integration reserves sequence numbers before sending. Restoring an older counter or running a cloned controller identity on two hosts can cause lights to reject commands. Removing the integration leaves the lights, room assignments and schedules unchanged.

## Development

The test environment uses Python 3.14.2 or later on Linux and Home Assistant Core 2026.12.2. The tests use synthetic accounts and simulated devices.

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements-ha-test.txt
.venv/bin/python -m pytest -q tests
python3 build_ha.py
```

The build writes a versioned ZIP to `dist/`. It includes the component and the installation guide.

Thanks to [malpern](https://github.com/malpern/oasis-lights-mac) for the Oasis device map and Bluetooth Mesh reference implementation, and [longweekendprojects](https://github.com/longweekendprojects/oasis-lights) for the RainMaker client.
