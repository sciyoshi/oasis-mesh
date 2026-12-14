# Research and validation

[Integration architecture](README.md) · [Protocol reference](protocol.md)

The central question was whether an existing Oasis light could respond without a successful cloud request. **Yes, for the power commands tested.** A signed-in Android app controlled a lamp while its IP traffic was blocked. A separate Linux client then controlled lights through Bluetooth Mesh using an authorized account import. Neither test required resetting a light, changing DNS or replacing firmware.

## Upstream work

These projects supplied independent implementations and observations. Links to specific files are pinned to the revisions used for comparison. The Home Assistant integration runs without either project installed.

| Reference | What to compare |
| --- | --- |
| [malpern/oasis-lights-mac](https://github.com/malpern/oasis-lights-mac) · [Device and software map](https://github.com/malpern/oasis-lights-mac/blob/8d8662be9027d6c6463a519787cd15319e8a0474/Research/OASIS_DEVICE_SOFTWARE_MAP.md) | Android 2.7.0 and iOS 2.7.1 observations, vendor messages, local control and delayed cloud updates |
| [OasisBridge](https://github.com/malpern/oasis-lights-mac/blob/8d8662be9027d6c6463a519787cd15319e8a0474/Sources/OasisBridge/OasisBridge.swift#L904-L920) | Independent Swift implementation and a synthetic power packet for checking the Python encoder |
| [Home Group snapshot reader](https://github.com/malpern/oasis-lights-mac/blob/8d8662be9027d6c6463a519787cd15319e8a0474/Research/oasis_snapshot.py#L60-L64) · [Automation protocol](https://github.com/malpern/oasis-lights-mac/blob/8d8662be9027d6c6463a519787cd15319e8a0474/Research/OASIS_AUTOMATION_PROTOCOL.md) | Group query parameters and why even an ordinary room record may contain unrelated automation data |
| [longweekendprojects/oasis-lights](https://github.com/longweekendprojects/oasis-lights) · [RainMaker client](https://github.com/longweekendprojects/oasis-lights/blob/9e0787291b1642d22a547708ce2253acc02fcdba/custom_components/oasis/api.py) | Account refresh, device-specific parameter names and node write format |

## Android power test

The test used Oasis for Android 3.1.0 (build 403, package `com.mixtiles.oasis`) on Android 15. The app joined an existing home. A Bluetooth relay connected the emulator's simulated radio to a real Mesh Proxy through Linux BlueZ. The relay is only part of the experiment. The integration uses [Home Assistant's Bluetooth manager](https://contributors.home-assistant.io/core/integrations/bluetooth/) directly.

We aligned four sources of evidence. Android logs identified the Access messages before encryption. The relay recorded the encrypted Proxy frames. The emulator's IP capture showed connection timing. A person watching the lamp confirmed whether it actually changed.

| Trial | Observations |
| --- | --- |
| App online | A two-light room command generated `C3 E5 02 00` and then `C3 E5 02 01`. The visible lamp cycled. |
| First attempt with IP blocked | The proxy disconnected before the taps. No Mesh send was recorded. This trial could not establish whether offline control worked. |
| IP blocked with a connected proxy | The app issued the same Access messages. Both cloud operations failed for each action. The visible lamp switched off and back on. The other room member was out of sight. |

The block applied only to the Oasis app. The lamp retained normal network connectivity. This experiment establishes that the app could deliver power commands over Bluetooth without reaching RainMaker. A whole-home internet outage and offline initial setup were outside the test.

### Timing of the cloud follow-up

Times below are milliseconds from the app logging a Bluetooth room command in the successful blocked trial. Both columns use the Android clock.

| Event | Off | On |
| --- | ---: | ---: |
| Access message created | 8 | 14 |
| Room update failed DNS lookup | 1047 | 1038 |
| App's ensure timer fired | 2001 | 2001 |
| Remote power dispatch to two nodes | 2006 | 2004 |
| Node parameter update failed DNS lookup | 2032 | 2025 |

The app diagnostics identified a room-level `PUT /user/node_group` followed by `PUT /user/nodes/params`. Online, encrypted traffic to the same service appeared about 1.04 and 2.04 seconds after each tap. The packet capture alone could not reveal the HTTPS request bodies.

This extends the upstream iOS observations to Android power control. The integration's **mirroring** option sends a node update after the local send. It neither reproduces those timers nor edits room records.

### Why a returning packet is insufficient

In the online trial, two Network notifications arrived about 165 and 150 ms after the final fragments of the off and on commands. Using the imported Mesh configuration, the Linux encoder reproduced all four outgoing packets from the two successful trials. It also reproduced both returning packets by reducing the original TTL from 5 to 4. The returning packets were relayed copies of our own commands. They contained no independent lamp state.

## Hardware and integration checks

| Check | Result and limits |
| --- | --- |
| Account discovery | Seven bound lighting elements matched seven RainMaker devices across five rooms. Three additional Mesh nodes were controllers. One Bluetooth scan saw just two matching proxies. |
| Direct Linux power | An Ambient 2 responded to unicast power commands. An A60 also responded through the Ambient's proxy. A disconnect delayed restoration and an on command had to be repeated. This motivated the bounded retries in the sender. |
| Home Assistant Core 2026.12.2 | The installed integration registered seven lights with tunable white controls. The Bluetooth client authenticated a live beacon. Registration does not establish reachability of all seven lights. |
| Brightness and temperature | The [test suite](../tests/test_ha.py) checks the sliders, conversion limits, Access bytes and simulated RainMaker payloads. Physical dimming and temperature changes through Home Assistant remain unverified. |
| Cloud fallback | Live login, token refresh and discovery succeeded. Tests simulate cloud writes and link failures. Physical delivery through RainMaker remains unverified. |

An Ambient 2 boot log identified an ESP32-C6, firmware 2.21.12, an SM5235E LED driver, 1–100% brightness and a 2000–4000 K white range. The integration uses these conservative limits. The log described an unprovisioned boot and cannot establish the active Mesh identity or the limits of every bulb variant.

## What remains unknown about Wi-Fi

The Android client contains an optional Espressif LAN path. It browses `_esp_local_ctrl._tcp.local.`, reads the `node_id` TXT field and selects a per-node Security 1 session. The code sends a protobuf property update to `/esp_local_ctrl/control` after session setup at `/esp_local_ctrl/session`. The property at index 1 contains UTF-8 JSON before encryption.

Two IPv4 discovery runs of 20 and 60 seconds found no matching service. No direct LAN control request appeared in the emulator's power trial. Multicast filtering, network layout or firmware differences could affect discovery. This component therefore uses the RainMaker cloud for Wi-Fi fallback.

[Espressif describes MQTT over mutual TLS](https://docs.rainmaker.espressif.com/docs/product_overview/concepts/node-cloud-communication/) for node-to-cloud traffic. The emulator capture covered the app's traffic only. The lamp's own broker, topics and network behavior during an outage remain unconfirmed.

## Checking another installation

1. Choose one visible light and record its current power, brightness and white temperature. Check `mesh_mapped` and `wifi_mapped` in Home Assistant.
2. Select **Bluetooth only**. Make one small reversible change, watch the lamp and restore its original setting. Record the physical result separately from the dashboard state.
3. To check fallback, use a test setup with no reachable Mesh proxy and a connected Wi-Fi light. Select the default policy and repeat the check. A `last_transport` value of `rainmaker` identifies the send path. Verify the lamp independently.
4. Restore the previous policy. When sharing results, include the model, firmware, Home Assistant version, policy and relative timings. Omit account data, device identifiers, Mesh keys, raw logs and captures.
