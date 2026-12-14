"""Join RainMaker and vendor model records by identity. No positional matching."""

import hashlib
import json
from collections.abc import Iterator

from .mesh import Mesh
from .models import CloudLight, Inventory, Lamp, RawRecord


def obj(value: object) -> RawRecord:
    for _ in range(3):
        if isinstance(value, dict):
            return value
        if not value or not isinstance(value, str):
            break
        value = json.loads(value)
    return {}


def addr(value: str | int) -> int:
    return int(value, 16) if isinstance(value, str) else value


def homes(groups: list[RawRecord]) -> dict[str, RawRecord]:
    return {
        g["group_id"]: g
        for g in groups
        if g.get("group_id") and obj(g.get("custom_data")).get("ble_mesh_config")
    }


def node_id(node: RawRecord) -> str | None:
    for field in ("id", "node_id"):
        value = node.get(field)
        if isinstance(value, str) and value:
            return value
    return None


def cloud_lights(nodes: list[RawRecord]) -> Iterator[CloudLight]:
    for node in nodes:
        identity = node_id(node)
        if identity is None:
            continue
        config = node.get("config") or {}
        info = config.get("info") or {}
        params = node.get("params") or {}
        for dev in config.get("devices") or []:
            name = dev.get("name")
            if not name or dev.get("type") not in (None, "esp.device.lightbulb"):
                continue
            p = params.get(name) or {}
            defs = {
                item["name"]: item for item in dev.get("params") or [] if "name" in item
            }
            keys: dict[str, str] = {}
            for logical, choices in (
                ("power", ("power", "switch")),
                ("brightness", ("brightness",)),
                ("kelvin", ("cct", "temperature", "color_temp")),
            ):
                for key in defs or p:
                    if key.lower() in choices and "write" in (
                        defs.get(key, {}).get("properties") or ["write"]
                    ):
                        keys[logical] = key
                        break
            if "power" not in keys:
                continue
            yield {
                "node": identity,
                "device": name,
                "keys": keys,
                "model": str(info.get("model") or "Oasis"),
                "firmware": info.get("fw_version"),
                "serial": p.get("Serial Number"),
                "mesh_name": p.get("meshName"),
                "display": p.get("Name") or name,
            }


def members(group: RawRecord) -> set[str]:
    ids = (node_id(n) if isinstance(n, dict) else n for n in group.get("nodes") or [])
    return {key for key in ids if isinstance(key, str)}


def discover(group: RawRecord, nodes: list[RawRecord]) -> Inventory:
    config = obj(obj(group["custom_data"])["ble_mesh_config"])
    db = obj(config.get("mesh_data") or config.get("meshData") or config)
    (net,) = db["netKeys"]
    (app,) = db["appKeys"]
    if net["index"] != app["boundNetKey"] or net.get("phase", 0) or db.get("ivUpdate"):
        raise ValueError("Unsupported Mesh state")
    Mesh(bytes.fromhex(net["key"]), bytes.fromhex(app["key"]))
    rooms: dict[str, str] = {}
    node_rooms: dict[str, str | None] = {}
    for r in group.get("sub_groups") or []:
        label = r.get("group_name")
        for key in (r.get("group_id"), obj(r.get("custom_data")).get("room_id")):
            if key and label:
                rooms[key] = label
        for key in members(r):
            node_rooms[key] = label or None
    group_rooms = {
        addr(g["address"]): rooms.get(g.get("name")) for g in db.get("groups", [])
    }
    reserved = [
        [addr(r["lowAddress"]), addr(r["highAddress"])]
        for prov in db.get("provisioners", [])
        for r in prov.get("allocatedUnicastRange", [])
    ]
    metadata = config.get("device_metadata") or []
    cloud = list(cloud_lights(nodes))
    lights: list[Lamp] = []
    linked: set[str] = set()
    seen: set[int] = set()
    for n in db["nodes"]:
        for element in n["elements"]:
            dest = addr(n["unicastAddress"]) + element["index"]
            if dest in seen or not 0 < dest < 0x8000:
                raise ValueError("Duplicate or invalid element")
            seen.add(dest)
            reserved.append([dest, dest])
            for m in element["models"]:
                if (
                    n.get("excluded")
                    or str(m["modelId"]).upper() != "02E5C00A"
                    or app["index"] not in m.get("bind", [])
                ):
                    continue
                name = n["name"]
                if not isinstance(name, str) or not name:
                    raise ValueError("Missing Mesh identity")
                meta = [d for d in metadata if d.get("deviceName") == name]
                md = meta[0] if len(meta) == 1 else {}
                # Refuse ambiguous or conflicting destinations.
                matches = [
                    d
                    for d in cloud
                    if (md.get("nodeId") and md["nodeId"] == d["node"])
                    or (md.get("serialNumber") and md["serialNumber"] == d["serial"])
                    or name == d["mesh_name"]
                ]
                record = matches[0] if len(matches) == 1 else None
                if record and md.get("nodeId") and md["nodeId"] != record["node"]:
                    record = None
                room = rooms.get(md.get("roomId"))
                if room is None and record is not None:
                    room = node_rooms.get(record["node"])
                if room is None:
                    room = next(
                        (
                            group_rooms[addr(g)]
                            for g in m.get("subscribe", [])
                            if group_rooms.get(addr(g)) is not None
                        ),
                        None,
                    )
                if record:
                    link = record["node"]
                    if link in linked:
                        raise ValueError("Conflicting cloud identities")
                    linked.add(link)
                lights.append(light(group["group_id"], record, room, name, dest))
    # Only add stand-alone Wi-Fi lights when every Mesh device has a known peer.
    if all(x.get("node") for x in lights):
        remaining = members(group) - linked - {x.get("nodeId") for x in metadata}
        for device in cloud:
            if device["node"] in remaining:
                lights.append(
                    light(
                        group["group_id"],
                        device,
                        node_rooms.get(device["node"]),
                        None,
                        None,
                    )
                )
    if not lights or len({x["uid"] for x in lights}) != len(lights):
        raise ValueError("Empty or ambiguous inventory")
    return {
        "home": group["group_id"],
        "net": net["key"],
        "app": app["key"],
        "reserved": reserved,
        "lights": lights,
    }


def light(
    home: str,
    record: CloudLight | None,
    room: str | None,
    name: str | None,
    dest: int | None,
) -> Lamp:
    model = record["model"] if record else "Oasis"
    title = (
        "Ambient"
        if "ambient" in model.lower()
        else "Bulb"
        if "a60" in model.lower()
        else "Light"
    )
    if name is not None and dest is not None:
        identity = [home, name, None]
        label = f"{room or 'Oasis'} {title} {dest:04X}"
    elif record:
        identity = [home, record["node"], record["device"]]
        label = record["display"]
    else:
        raise ValueError("Light has no identity")
    suffix = hashlib.sha256(json.dumps(identity).encode()).hexdigest()
    lamp: Lamp = {
        "uid": suffix,
        "label": label,
        "room": room,
        "name": name,
        "address": dest,
    }
    if record:
        lamp.update(
            node=record["node"],
            device=record["device"],
            keys=record["keys"],
            model=record["model"],
            firmware=record["firmware"],
        )
    return lamp
