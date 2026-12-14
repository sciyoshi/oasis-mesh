# Oasis for Home Assistant

Oasis is an unofficial **custom integration** for Mixtiles Oasis lights in Home Assistant. It discovers your lights through your Oasis account and controls them over Bluetooth Mesh. Supported lights expose power, brightness and white temperature from 2000 to 4000 K.

**Setup requires internet access.** Once configured, Home Assistant can restart and control lights over Bluetooth while offline. The optional Wi-Fi fallback uses Oasis's RainMaker cloud and requires internet access.

### How does this compare with oasis-lights?

[longweekendprojects/oasis-lights](https://github.com/longweekendprojects/oasis-lights) controls the same Mixtiles lights through the ESP RainMaker cloud. It requires internet access for commands and offers no local Bluetooth control. Its RainMaker client informed our cloud implementation.

This integration tries Bluetooth Low Energy (BLE) Mesh first. By default, it falls back to RainMaker when the Bluetooth connection or write fails. Choose **Bluetooth only** to keep commands local and disable background cloud polling.

## Installation

**Install manually.** Oasis runs inside Home Assistant. You don't need HACS, an add-on, an Android emulator or a separate bridge service. This version is distributed as source or a ZIP. It has no published HACS listing or verified [HACS custom repository](https://www.hacs.xyz/docs/faq/custom_repositories/).

### Before you start

- Set up the lights in the Oasis app first. Have your Oasis email and password ready. Accounts that only use social sign-in are unsupported.
- For offline control, set up [Home Assistant Bluetooth](https://www.home-assistant.io/integrations/bluetooth/) with a local adapter or a proxy that supports active connections. At least one powered Oasis light that acts as a Mesh proxy must be in range.
- This version supports homes with one Mesh network key and one application key. The [Oasis Lights for Mac](https://github.com/malpern/oasis-lights-mac) companion integration uses the same internal domain, `oasis_mesh`. Only one can be installed at a time.

### Copy the integration

1. Open the [Home Assistant configuration directory](https://www.home-assistant.io/docs/configuration/#to-find-the-configuration-directory) containing `configuration.yaml`. On Home Assistant OS this is `/config`. For Home Assistant Container, use the host folder mounted at `/config`.
2. [Download the source ZIP](https://github.com/sciyoshi/oasis-mesh/archive/refs/heads/main.zip) and extract it on your computer. Open the extracted `oasis-mesh-main` folder. If you already have a versioned ZIP such as `oasis-0.1.0.zip`, extract it and open its root folder instead.
3. Create `custom_components` in the configuration directory if needed. From the extracted files or source tree, copy the entire `custom_components/oasis_mesh` folder into that directory. Keep the folder name `oasis_mesh`.
4. Check the layout below, then restart Home Assistant. No YAML changes are required.

```text
/config/
├── configuration.yaml
└── custom_components/
    └── oasis_mesh/
        ├── __init__.py
        ├── manifest.json
        └── … other integration files
```

### Connect your account and test a light

1. Open **Settings → Devices & services → Add integration** and search for **Oasis**. If it is missing, check the folder layout, restart Home Assistant and refresh the browser. Check **Settings → System → Logs** for `oasis_mesh` errors.
2. Sign in with your Oasis email and password. Select a home if prompted. Oasis creates an individual light entity for each supported light and suggests areas based on your rooms.
3. Open a light you can see. Toggle power or move the brightness or color temperature slider if available. Confirm the physical light changes, then restore its original setting.
4. To verify local control, choose **Configure → Bluetooth only** on the Oasis entry and repeat the test. In **Developer tools → States**, select that light and look for `last_transport: bluetooth`. Return to the default policy if you want cloud fallback.

To operate a room as a unit, create a Home Assistant light group. After adding, removing or moving lights in the Oasis app, use **Reconfigure** on the integration entry to refresh the inventory. Review custom entity names and areas after a move.

### Updating an existing installation

Replace only `custom_components/oasis_mesh` with the new copy and restart Home Assistant. Keep the existing integration entry and [sequence database](#privacy-and-reliability). The display name changed to **Oasis** without changing the internal domain. Existing users can keep their entities and automations.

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

## Documentation

The source repository includes three guides in `docs/`.

- [How the integration works](docs/README.md) follows a light from account discovery to command delivery and state updates.
- [Protocol reference](docs/protocol.md) covers Bluetooth Mesh, the RainMaker API and a worked brightness and white temperature example.
- [Research and validation](docs/research.md) describes the hardware tests, upstream projects and remaining unknowns.

## Development

Use **uv** from the repository root. The development environment uses Python 3.14 (3.14.2 or later) on Linux and Home Assistant Core 2026.12.2. The tests use synthetic accounts and simulated devices.

```sh
uv sync --locked
uv run ruff format --check
uv run ruff check
uv run ty check
uv run pytest
uv run python build_ha.py
```

Ruff checks formatting, imports, annotations, async code, exception handling, datetime usage and pytest conventions. Use `uv run ruff format` to apply formatting. ty runs every rule at error severity across the integration, tests and build script. Run `uv run ty check` to use these settings. Commit `uv.lock` alongside dependency changes in `pyproject.toml`.

On NixOS with the default stub loader, the Linux wheels for Ruff and ty may need a local interpreter path. If either tool fails to start, run the following after syncing the environment. This changes only the executables in `.venv`.

```sh
uv sync --locked --reinstall-package ruff --reinstall-package ty --link-mode copy
nix shell nixpkgs#patchelf -c patchelf \
  --set-interpreter "$(nix eval --raw nixpkgs#stdenv.cc.bintools.dynamicLinker)" \
  --set-rpath "$(nix eval --raw nixpkgs#stdenv.cc.cc.lib.outPath)/lib" \
  .venv/bin/ruff .venv/bin/ty
```

The build writes a versioned ZIP to `dist/`. It includes the component and the installation guide.

Thanks to [malpern](https://github.com/malpern/oasis-lights-mac) for the Oasis device map and Bluetooth Mesh reference implementation, and [longweekendprojects](https://github.com/longweekendprojects/oasis-lights) for the RainMaker client.
