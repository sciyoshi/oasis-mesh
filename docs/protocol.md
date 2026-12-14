# Oasis protocol reference

[Integration architecture](README.md) · [Research and validation](research.md)

This page describes the subset implemented by Oasis 0.2.0. Hexadecimal examples use synthetic inputs. The [Bluetooth SIG Mesh Protocol](https://www.bluetooth.com/wp-content/uploads/Files/Specification/HTML/mshprt_v1-1-1_1761227399/MshPRT_v1.1.1/out/en/index-en.html) defines the transport and security layers. The vendor commands draw on [malpern's Oasis device map](https://github.com/malpern/oasis-lights-mac/blob/8d8662be9027d6c6463a519787cd15319e8a0474/Research/OASIS_DEVICE_SOFTWARE_MAP.md) and [our Android observations](research.md#android-power-test).

## Bluetooth interface

| Identifier | Role |
| --- | --- |
| `0x1828` | Mesh Proxy GATT service on an already provisioned light |
| `0x2ADD` | Proxy Data In, client writes without response |
| `0x2ADE` | Proxy Data Out, client subscribes to notifications |
| `0x1827` | Mesh Provisioning service, unused by this integration |
| `0x02E5C00A` | Oasis vendor model, company `0x02E5` and model `0xC00A` |

The [Bluetooth client](../custom_components/oasis/transport.py) looks through Home Assistant's connectable advertisements for a saved light name and service data `00` followed by the eight-byte Network ID derived from the network key. It subscribes to Data Out and authenticates a Secure Network Beacon before sending. A matching advertisement alone is insufficient. The beacon supplies the IV Index, a network-wide counter used in Mesh encryption. The client rejects nonzero beacon flags because it does not implement key refresh or IV Update transitions.

The destination is the node's primary unicast address plus the index of its bound vendor-model element. The Android app can send a single command to a Mesh room group. This component sends individual unicast commands, including when Home Assistant fans out an action to members of a light group.

## Vendor Access messages

The first byte selects an operation. The next two bytes are the company ID in little-endian order, `E5 02`. The remaining parameters depend on the operation.

| Action | Access bytes | Encoding |
| --- | --- | --- |
| Off | `C3 E5 02 00` | Boolean false |
| On | `C3 E5 02 01` | Boolean true |
| Select white mode | `CC E5 02 02` | Mode 2, sent before temperature |
| Set white temperature | `C5 E5 02 kk kk` | Unsigned 16-bit kelvin, little-endian |
| Set brightness | `C4 E5 02 pp tt tt tt tt` | One percent byte followed by unsigned 32-bit Unix seconds, little-endian |

[OasisLight](../custom_components/oasis/light.py) treats brightness zero as off. For nonzero brightness it rounds `value × 100 / 255` and clamps the result to 1–100. It clamps temperature to 2000–4000 K. The [encoder](../custom_components/oasis/mesh.py) starts each turn-on request with power on, then includes the requested temperature and brightness operations. The upstream map also describes a combined `D2` operation. This implementation sends the separate operations above.

## Worked example

For a synthetic bulb, the following Home Assistant action requests 3000 K and brightness 128 out of 255.

```yaml
action: light.turn_on
target:
  entity_id: light.example_bulb
data:
  brightness: 128
  color_temp_kelvin: 3000
```

The result is 50% (`0x32`) and 3000 K (`0x0BB8`). Using the fixed test timestamp `0x12345678`, one pass emits these four Access messages in order.

```text
C3 E5 02 01                power on
CC E5 02 02                select white mode
C5 E5 02 B8 0B             3000 K
C4 E5 02 32 78 56 34 12    50% and timestamp
```

The transport repeats the complete list three times with a fresh sequence number per message. This example consumes 12 sequence numbers per full attempt. A power-only request consumes three. The delay after each message is 110 ms for multi-message requests and 350 ms for power alone.

For a cloud destination whose configured device name is `Light` and whose writable parameters are `Power`, `Brightness` and `CCT`, the equivalent request body for `PUT /user/nodes/params` is

```json
[
  {
    "node_id": "example-node",
    "payload": {
      "Light": {"Power": true, "Brightness": 50, "CCT": 3000}
    }
  }
]
```

The integration resolves these names from the node definition and requires a mapping for every requested field. The device name in the payload can differ from the Home Assistant entity name.

## From Access message to GATT write

Writing the four plaintext power bytes directly to Data In would omit the Mesh protocol layers. [Mesh.packet](../custom_components/oasis/mesh.py) implements unsegmented Access messages up to 11 bytes.

1. Encrypt and authenticate the Access message with the application key using AES-CCM. Add the lower transport header with the application key identifier.
2. Protect the destination and transport payload with the network encryption key. Both layers use a four-byte message integrity check. The network header includes TTL, sequence and source. The default TTL is 5.
3. Obfuscate the network header using the privacy key. Prefix the IV Index parity bit and network identifier.
4. Split the Network PDU into chunks of at most 19 bytes. Each GATT write adds a one-byte Proxy header. For Network PDUs the header is `00` for a complete message, or `40`, `80`, `C0` for first, continuation and last fragments.

The 4-byte power message becomes a 22-byte Network PDU and two writes of 20 and 4 bytes. These are Proxy fragments of one unsegmented Mesh message. The [wire test](../tests/test_ha.py) checks the result against a synthetic [OasisBridge test vector](https://github.com/malpern/oasis-lights-mac/blob/8d8662be9027d6c6463a519787cd15319e8a0474/Sources/OasisBridge/OasisBridge.swift).

### Sequence numbers and restarts

The [allocator](../custom_components/oasis/transport.py) keeps one row per Network ID in `.storage/oasis_sequences.sqlite`. Upgrades reuse `.storage/oasis_mesh_sequences.sqlite` in place to preserve the source address and counter. If both files exist, Bluetooth sends stop to avoid choosing a stale counter. On first use it chooses a source in `0x0400–0x0FFF` outside imported element addresses and provisioner ranges. This reservation is local. It does not change the account's Mesh database.

A transaction commits the next counter before any write. A disconnect can leave a gap, but a retry gets fresh numbers. The allocator rejects a source conflict, an older IV Index and exhaustion of the 24-bit sequence space. Preserve the database when migrating and stop the old controller before bringing up a copy.

## RainMaker API

The [account client](../custom_components/oasis/api.py) uses the Oasis deployment's HTTPS base URL, defined by `BASE`. The [upstream RainMaker client](https://github.com/longweekendprojects/oasis-lights/blob/9e0787291b1642d22a547708ce2253acc02fcdba/custom_components/oasis/api.py) documents the same node-oriented API.

| Request | Use in this component |
| --- | --- |
| `POST /login2` | Sign in with email and password, or refresh the session with the saved refresh token |
| `GET /user/node_group?node_list=true&sub_groups=true` | Read home membership, room metadata and `custom_data.ble_mesh_config` |
| `GET /user/nodes?node_details=true` | Discover device capabilities and poll reported state |
| `PUT /user/nodes/params` | Send the requested settings to one matched device |

The [inventory parser](../custom_components/oasis/inventory.py) handles nested JSON in `mesh_data` and uses `device_metadata` for identity matching. It keeps the network and application keys needed for local control and excludes per-node device keys. The integration never writes Home Group data, schedules or provisioning settings.
