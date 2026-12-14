# How Oasis works

[Installation](../README.md#installation) · [Protocol reference](protocol.md) · [Research and validation](research.md)

Home Assistant learns **which lights belong to a home** from Oasis. It learns **how to reach the Mesh** from nearby Bluetooth advertisements. The two lists can have very different sizes. In one test, the account listed seven lights and the adapter saw two matching Mesh proxies. One proxy let us control a different lamp.

## From sign-in to a light entity

1. The [config flow](../custom_components/oasis_mesh/config_flow.py) signs in, lists homes with a Mesh configuration and retrieves node details. If several homes qualify, you choose one. Reauthentication and reconfiguration must find that same home.
2. The [inventory builder](../custom_components/oasis_mesh/inventory.py) reads the home's Mesh database. It selects elements with the Oasis vendor model bound to the application key. A controller can appear in the database without qualifying as a light.
3. For each element, it looks up the Mesh name in the device metadata. The RainMaker node ID, serial number or reported Mesh name can identify a cloud device. An ambiguous match or a conflicting node ID leaves the element without a cloud route. Matching never depends on array order or a room's display name.
4. The [light platform](../custom_components/oasis_mesh/light.py) creates one entity per selected light. It uses room membership to suggest an area. The unique ID for a Mesh light derives from the home ID and Mesh name, so a room rename alone does not change it.

Home Assistant stores the inventory with the config entry. Startup can create entities before the first cloud poll. Polling refreshes state for known lights. To import membership changes, use **Reconfigure**. The component can also include Wi-Fi-only lights from the selected group once every Mesh light has a cloud match.

### Which controls appear?

The integration checks the writable parameter names in the matched node's device definition. With no definitions, it checks the reported parameters. A light with a Mesh address alone can still receive power commands. A cloud match also tells Home Assistant which additional controls to show, even when Bluetooth carries the commands.

| Discovered controls | Home Assistant color mode | Dashboard controls |
| --- | --- | --- |
| Power only or no cloud match | `onoff` | Power |
| Power and brightness | `brightness` | Power and dimming |
| Power, brightness and white temperature | `color_temp` | Power, dimming and 2000–4000 K white |

## Following a command

Suppose a user selects 50% brightness and 3000 K on a bulb. The [hub](../custom_components/oasis_mesh/__init__.py) serializes commands for that home. Both transports receive the same requested state. The [wire example](protocol.md#worked-example) shows the bytes and JSON.

```mermaid
flowchart TD
    A[Home Assistant light action] --> B{Mesh address?}
    B -->|Yes| C[Reuse a connection or authenticate a proxy]
    C --> D{Bluetooth writes completed?}
    D -->|Yes| E{Mirroring enabled?}
    E -->|No| F[Record Bluetooth send]
    E -->|Yes| G[Also try RainMaker]
    B -->|No| H{Cloud allowed and mapped?}
    D -->|No| H
    H -->|Yes| I[Send through RainMaker]
    H -->|No| J[Return an action error]
```

A **Home Assistant Bluetooth proxy** extends the host's radio coverage. A **Bluetooth Mesh Proxy** is an Oasis light that accepts a Bluetooth connection and forwards Mesh packets. Home Assistant can reach the latter through a local radio or a connectable Bluetooth proxy. The target address inside the packet determines which light receives the command.

The [transport](../custom_components/oasis_mesh/transport.py) reuses an authenticated connection for up to 25 idle seconds. When connecting, it prefers the target itself if it advertises a matching proxy, then considers signal strength. It can try a second proxy after a failure. Each new connection gets up to eight seconds to connect and authenticate within a 19-second Bluetooth send budget.

**A successful write can still leave a lamp unchanged.** The Mesh commands have no application acknowledgment. Default fallback handles a detectable link failure. Mirroring also sends the requested state to RainMaker after a successful local write. If that extra request fails, Home Assistant keeps the local result. When neither route succeeds, the action returns an error.

## Reading state and diagnosing failures

The entity restores its last known state on startup and assumes a successful send took effect. Cloud-enabled modes poll every 45 seconds. The hub skips reports from explicitly disconnected nodes and skips a lamp if the poll began less than 20 seconds after its last successful send. This gives the cloud time to catch up. Offline, the displayed state may stay stale if another controller changes the lamp.

In **Developer tools → States**, select a light and inspect these attributes.

| Observation | Meaning and next check |
| --- | --- |
| `mesh_mapped: true` but the light does not respond | The inventory has an address. Check Bluetooth coverage and whether another client is occupying a proxy. A mapped Mesh entity stays available even when no proxy is nearby. |
| `wifi_mapped: false` or only a power button | Check that the light appears in the selected Oasis home, then reconfigure to refresh the mapping and capabilities. |
| `last_transport: bluetooth` | Home Assistant completed the Bluetooth writes. If the lamp missed them, try mirroring or improve coverage. |
| `last_transport: rainmaker` | Only the cloud send succeeded. Check the Bluetooth route before relying on offline control. |
| `last_transport: bluetooth+rainmaker` | Both sends completed. A later state report or physical observation is still useful. |

An expired cloud login starts reauthentication. Existing local control remains available. Bluetooth-only mode suppresses background cloud requests and makes Wi-Fi-only entities unavailable. See the [storage precautions](../README.md#privacy-and-reliability) before moving an installation.
