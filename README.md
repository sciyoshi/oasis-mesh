# Oasis for Home Assistant

Oasis is an unofficial **custom integration** for Mixtiles Oasis lights in Home Assistant. It discovers your lights through your Oasis account and controls them over Bluetooth Mesh. Supported lights expose power, brightness and white temperature from 2000 to 4000 K.

**Setup requires internet access.** Once configured, Home Assistant can restart and control lights over Bluetooth while offline. The optional Wi-Fi fallback uses Oasis's RainMaker cloud and requires internet access.

## Installation

**Install manually.** Oasis runs inside Home Assistant. You don't need HACS, an add-on, an Android emulator or a separate bridge service. This version is distributed as source or a ZIP. It has no published HACS listing or verified [HACS custom repository](https://www.hacs.xyz/docs/faq/custom_repositories/).

### Before you start

- Set up the lights in the Oasis app first. Have your Oasis email and password ready. Accounts that only use social sign-in are unsupported.
- For offline control, set up [Home Assistant Bluetooth](https://www.home-assistant.io/integrations/bluetooth/) with a local adapter or a proxy that supports active connections. At least one powered Oasis light that acts as a Mesh proxy must be in range.
- This version supports homes with one Mesh network key and one application key.
- Check for an existing `custom_components/oasis` folder before copying files. [Oasis Smart Lights](https://github.com/longweekendprojects/oasis-lights) is a separate cloud integration for the same Mixtiles lights. Both integrations use the `oasis` domain, so only one can be installed at a time. If you have this project's earlier `oasis_mesh` version, follow the [upgrade steps](#updating-an-existing-installation) first.

### Copy the integration

1. Open the [Home Assistant configuration directory](https://www.home-assistant.io/docs/configuration/#to-find-the-configuration-directory) containing `configuration.yaml`. On Home Assistant OS this is `/config`. For Home Assistant Container, use the host folder mounted at `/config`.
2. Unzip the versioned archive (for example, `oasis-0.2.0.zip`) on your computer. If you have the source repository, use its root folder instead.
3. Create `custom_components` in the configuration directory if needed. From the extracted files or source tree, copy the entire `custom_components/oasis` folder into that directory. Keep the folder name `oasis`.
4. Check the layout below, then restart Home Assistant. No YAML changes are required.

```text
/config/
├── configuration.yaml
└── custom_components/
    └── oasis/
        ├── __init__.py
        ├── manifest.json
        └── … other integration files
```

### Connect your account and test a light

1. Open **Settings → Devices & services → Add integration** and search for **Oasis**. If it is missing, check the folder layout, restart Home Assistant and refresh the browser. Check **Settings → System → Logs** for `oasis` errors.
2. Sign in with your Oasis email and password. Select a home if prompted. Oasis creates an individual light entity for each supported light and suggests areas based on your rooms.
3. Open a light you can see. Toggle power or move the brightness or color temperature slider if available. Confirm the physical light changes, then restore its original setting.
4. To verify local control, choose **Configure → Bluetooth only** on the Oasis entry and repeat the test. In **Developer tools → States**, select that light and look for `last_transport: bluetooth`. Return to the default policy if you want cloud fallback.

To operate a room as a unit, create a Home Assistant light group. After adding, removing or moving lights in the Oasis app, use **Reconfigure** on the integration entry to refresh the inventory. Review custom entity names and areas after a move.

### Updating an existing installation

**Already using this integration under `oasis`?** Replace `custom_components/oasis` with the updated folder and restart Home Assistant. Keep your existing integration entry.

**Moving from `oasis_mesh` (0.1.0) to `oasis` (0.2.0)** requires a one-time setup. Home Assistant treats the new domain as a different integration.

1. Back up Home Assistant. Record any custom entity IDs, names, areas and delivery settings. Make sure you can sign in to Oasis.
2. While the old files are still installed, remove the old entry in **Settings → Devices & services**. Move `custom_components/oasis_mesh` outside `custom_components`. Leave the [sequence database](#privacy-and-reliability) in place. The new version reuses it automatically.
3. [Copy the new folder](#copy-the-integration), restart Home Assistant and [connect your account](#connect-your-account-and-test-a-light). Leave your lights paired in the Oasis app.
4. Restore your preferred delivery settings, areas and entity IDs. Check dashboards and automations, especially those that reference devices directly. Device IDs may change.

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

Preserve `.storage/oasis_sequences.sqlite` or, on upgraded installations, `.storage/oasis_mesh_sequences.sqlite`. Keep the original file in place and avoid creating a second one. The integration reserves sequence numbers before sending. Restoring an older counter or running a cloned controller identity on two hosts can cause lights to reject commands. Removing the integration leaves the lights, room assignments and schedules unchanged.

## Documentation

The source repository includes three guides in `docs/`.

- [How the integration works](docs/README.md) follows a light from account discovery to command delivery and state updates.
- [Protocol reference](docs/protocol.md) covers Bluetooth Mesh, the RainMaker API and a worked brightness and white temperature example.
- [Research and validation](docs/research.md) describes the hardware tests, upstream projects and remaining unknowns.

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
