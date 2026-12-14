"""Exercise the actual Home Assistant flow and light platform without controlling hardware."""

import asyncio
import json
import tempfile
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest
from homeassistant import bootstrap, config_entries, core, loader
from homeassistant.exceptions import HomeAssistantError
from homeassistant.setup import async_setup_component

from custom_components.oasis.api import Account, AuthError, CloudError
from custom_components.oasis.inventory import discover
from custom_components.oasis.mesh import Mesh, commands, mac, power
from custom_components.oasis.transport import Link, LinkError, allocate, frames

DOMAIN = "oasis"


def fixtures():
    mesh = {
        "netKeys": [{"index": 0, "key": bytes(range(16)).hex()}],
        "appKeys": [{"boundNetKey": 0, "index": 0, "key": bytes(range(16, 32)).hex()}],
        "groups": [{"address": "c004", "name": "roomid"}],
        "nodes": [
            {
                "name": f"OASIS_{i}",
                "unicastAddress": i,
                "deviceKey": "excluded",
                "elements": [
                    {
                        "index": 0,
                        "models": [
                            {
                                "modelId": "02E5C00A",
                                "bind": [0] if i else [],
                                "subscribe": ["C004"],
                            }
                        ],
                    }
                ],
            }
            for i in range(1, 3)
        ],
        "provisioners": [
            {"allocatedUnicastRange": [{"lowAddress": "0001", "highAddress": "0100"}]}
        ],
    }
    md = [
        {
            "roomId": "roomid",
            "nodeId": f"node{i}",
            "deviceName": f"OASIS_{i}",
            "serialNumber": f"serial{i}",
        }
        for i in (2, 1)
    ]
    group = {
        "group_id": "homeid",
        "group_name": "Demo",
        "custom_data": {
            "ble_mesh_config": {"mesh_data": json.dumps(mesh), "device_metadata": md}
        },
        "sub_groups": [{"group_name": "Den", "custom_data": {"room_id": "roomid"}}],
    }
    nodes = [
        {
            "id": f"node{i}",
            "config": {
                "info": {"model": "ambient_2_0"},
                "devices": [{"name": "Light", "type": "esp.device.lightbulb"}],
            },
            "params": {
                "Light": {
                    "Power": True,
                    "Brightness": 25,
                    "CCT": 2700,
                    "Serial Number": f"serial{i}",
                }
            },
        }
        for i in (2, 1)
    ]
    return group, nodes


async def smoke(path):
    hass = core.HomeAssistant(str(path))
    hass.config.skip_pip = True
    loader.async_setup(hass)
    hass.config_entries = config_entries.ConfigEntries(hass, {})
    await loader.async_get_custom_components(hass)
    assert await bootstrap.async_load_base_functionality(hass)
    # No physical adapter, supervisor or HTTP listener needed in this test.
    hass.config.components.add("bluetooth")
    assert await async_setup_component(hass, "light", {})
    g, n = fixtures()

    async def login(self, password):
        assert password == "test-only"
        self.refresh = "test-refresh"

    with (
        patch("custom_components.oasis.async_get_clientsession"),
        patch("custom_components.oasis.config_flow.async_get_clientsession"),
        patch.object(Account, "login", login),
        patch.object(Account, "groups", AsyncMock(return_value=[g])),
        patch.object(Account, "nodes", AsyncMock(return_value=n)),
        patch.object(Account, "write", AsyncMock()) as write,
        patch.object(Link, "send", AsyncMock()) as send,
    ):
        flow = hass.config_entries.flow
        form = await flow.async_init(DOMAIN, context={"source": "user"})
        assert form["type"] == "form"
        result = await flow.async_configure(
            form["flow_id"], {"email": "test@example.invalid", "password": "test-only"}
        )
        assert result["type"] == "create_entry"
        entry = result["result"]
        assert "test-only" not in str(entry.data) and "excluded" not in str(entry.data)
        await hass.async_block_till_done()
        assert entry.domain == "oasis"
        assert entry.state == config_entries.ConfigEntryState.LOADED
        states = hass.states.async_all("light")
        assert len(states) == 2 and all(s.state == "on" for s in states)
        for light in states:
            assert "color_temp" in light.attributes["supported_color_modes"]
            assert light.attributes["min_color_temp_kelvin"] == 2000
            assert light.attributes["max_color_temp_kelvin"] == 4000
        eid = next(s.entity_id for s in states if "0001" in s.entity_id)
        for brightness, percent, kelvin in (
            (1, 1, 2000),
            (128, 50, 3000),
            (255, 100, 4000),
        ):
            await hass.services.async_call(
                "light",
                "turn_on",
                {
                    "entity_id": eid,
                    "brightness": brightness,
                    "color_temp_kelvin": kelvin,
                },
                blocking=True,
            )
            assert send.await_args.args[1] == {
                "power": True,
                "brightness": percent,
                "kelvin": kelvin,
            }
            assert hass.states.get(eid).attributes["color_temp_kelvin"] == kelvin
        send.reset_mock()
        await hass.services.async_call(
            "light", "turn_off", {"entity_id": eid}, blocking=True
        )
        send.assert_awaited_once()
        write.assert_not_called()
        assert hass.states.get(eid).state == "off"
        send.side_effect = LinkError()
        await hass.services.async_call(
            "light",
            "turn_on",
            {"entity_id": eid, "brightness": 128, "color_temp_kelvin": 3000},
            blocking=True,
        )
        write.assert_awaited_once_with(
            "node1", "Light", {"Power": True, "Brightness": 50, "CCT": 3000}
        )
        assert hass.states.get(eid).attributes["last_transport"] == "rainmaker"
        # Local-only mode must survive a cold reload and never use the fallback.
        write.reset_mock()
        Account.nodes.reset_mock()
        Account.nodes.side_effect = CloudError()
        opts = hass.config_entries.options
        form = await opts.async_init(entry.entry_id)
        result = await opts.async_configure(form["flow_id"], {"policy": "local"})
        assert result["type"] == "create_entry"
        await hass.async_block_till_done()
        assert entry.runtime_data.policy == "local"
        await entry.runtime_data.async_refresh()
        Account.nodes.assert_not_called()
        with pytest.raises(HomeAssistantError):
            await hass.services.async_call(
                "light", "turn_off", {"entity_id": eid}, blocking=True
            )
        write.assert_not_called()
        send.side_effect = None
        await hass.services.async_call(
            "light", "turn_on", {"entity_id": eid}, blocking=True
        )
        assert hass.states.get(eid).attributes["last_transport"] == "bluetooth"
        # Force another cold start with the cloud unavailable and the default policy.
        hass.config_entries.async_update_entry(entry, options={"policy": "fallback"})
        await hass.async_block_till_done()
        assert entry.state == config_entries.ConfigEntryState.LOADED
        assert entry.runtime_data.policy == "fallback"
        await hass.services.async_call(
            "light", "turn_off", {"entity_id": eid}, blocking=True
        )
        assert hass.states.get(eid).state == "off"
        Account.nodes.side_effect = None
        for source in ("reconfigure", "reauth"):
            form = await flow.async_init(
                DOMAIN, context={"source": source, "entry_id": entry.entry_id}
            )
            result = await flow.async_configure(
                form["flow_id"],
                {"email": "test@example.invalid", "password": "test-only"},
            )
            assert result["reason"] == f"{source}_successful"
            await hass.async_block_till_done()
            assert entry.state == config_entries.ConfigEntryState.LOADED
        assert await hass.config_entries.async_unload(entry.entry_id)
        assert all(s.state == "unavailable" for s in hass.states.async_all("light"))
    await hass.async_stop(force=True)


def test_ha():
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp)
        (path / "custom_components").symlink_to(
            Path(__file__).resolve().parents[1] / "custom_components"
        )
        asyncio.run(smoke(path))


def test_inventory_join():
    g, n = fixtures()
    data = discover(g, n)
    a, b = data["lights"]
    assert a["node"] == "node1" and b["node"] == "node2"
    assert a["room"] == "Den" and a["address"] == 1
    assert a["uid"] == discover(g, n[::-1])["lights"][0]["uid"]
    n[0]["params"]["Light"]["Serial Number"] = "serial1"
    assert "node" not in discover(g, n)["lights"][0]


def test_replay_guard(tmp_path):
    source, start = allocate(tmp_path, b"network", [[1, 1024]], 2, 3)
    assert source > 1024 and start == 0
    assert allocate(tmp_path, b"network", [], 2, 1) == (source, 3)
    with pytest.raises(LinkError):
        allocate(tmp_path, b"network", [], 1, 1)
    with pytest.raises(LinkError):
        allocate(tmp_path, b"network", [[source, source]], 2, 1)


def test_sequence_database_upgrade(tmp_path):
    source, _ = allocate(tmp_path, b"network", [], 2, 3)
    current = tmp_path / "oasis_sequences.sqlite"
    legacy = tmp_path / "oasis_mesh_sequences.sqlite"
    current.rename(legacy)
    assert allocate(tmp_path, b"network", [], 2, 1) == (source, 3)
    assert not current.exists()
    current.touch()
    with pytest.raises(LinkError):
        allocate(tmp_path, b"network", [], 2, 1)


def test_wire():
    net = Mesh(bytes(range(16)), bytes(range(16, 32)))
    pdu = net.packet(256, 2, 0x1234, 0, power(True))
    assert pdu.hex() == "1cc8ea83a6760de41c10675036d1290e32997b7294de"
    pieces = list(frames(pdu))
    assert [p[0] for p in pieces] == [64, 192]
    assert b"".join(p[1:] for p in pieces) == pdu
    messages = commands({"power": True, "kelvin": 3000, "brightness": 50}, 0x12345678)
    assert [v.hex() for v in messages] == [
        "c3e50201",
        "cce50202",
        "c5e502b80b",
        "c4e5023278563412",
    ]


def test_auth_and_write():
    async def run():
        api = Account(None, "demo@example.invalid", refresh="saved")
        api._request = AsyncMock(
            side_effect=[
                {"accesstoken": "new"},
                {"node_details": []},
                [{"status": "success"}],
            ]
        )
        await api.nodes()
        assert api._request.await_args_list[0].args[2] == {
            "user_name": "demo@example.invalid",
            "refreshtoken": "saved",
        }
        await api.write("node1", "Room light", {"Power": False})
        api._request.assert_awaited_with(
            "PUT",
            "/user/nodes/params",
            [{"node_id": "node1", "payload": {"Room light": {"Power": False}}}],
            "new",
        )
        api._request.side_effect = AuthError
        with pytest.raises(AuthError):
            await api.nodes()
        api._request.side_effect = None
        api._request.return_value = {"status": "failure"}
        api._expires = float("inf")
        with pytest.raises(CloudError):
            await api.write("node1", "Light", {"Power": True})

    asyncio.run(run())


def test_real_sender_fake_bluetooth(tmp_path):
    from types import SimpleNamespace

    from bleak.exc import BleakError

    from custom_components.oasis.transport import DATA_IN, PROXY

    async def run():
        g, n = fixtures()
        inventory = discover(g, n)
        hass = SimpleNamespace(
            loop=asyncio.get_running_loop(),
            config=SimpleNamespace(path=lambda *args: tmp_path),
            async_add_executor_job=asyncio.to_thread,
        )
        link = Link(hass, inventory)
        target = inventory["lights"][0]

        def info(address, name):
            return SimpleNamespace(
                name=name,
                rssi=-50,
                device=address,
                address=address,
                service_data={PROXY: b"\0" + link.mesh.network_id},
            )

        proxies = [info("other", "Unknown"), info("a", "OASIS_1"), info("b", "OASIS_2")]
        fields = b"\0" + link.mesh.network_id + bytes(4)
        beacon = b"\1" + fields + mac(link.mesh.beacon_key, fields)[:8]

        async def start(char, cb):
            cb(None, b"\x41" + beacon[:19])
            cb(None, b"\xc1" + beacon[19:])

        def client(address):
            return SimpleNamespace(
                address=address,
                is_connected=True,
                start_notify=start,
                write_gatt_char=AsyncMock(),
                disconnect=AsyncMock(),
            )

        failed, ok = client("a"), client("b")
        failed.write_gatt_char.side_effect = BleakError("gone")
        with (
            patch(
                "custom_components.oasis.transport.bluetooth.async_discovered_service_info",
                return_value=proxies,
            ),
            patch(
                "custom_components.oasis.transport.establish_connection",
                AsyncMock(side_effect=[failed, ok]),
            ),
            patch(
                "custom_components.oasis.transport.asyncio.sleep",
                new_callable=AsyncMock,
            ),
        ):
            await link.send(target, {"power": True})
            failed.disconnect.assert_awaited_once()
            assert ok.write_gatt_char.await_count == 6
            for call in ok.write_gatt_char.await_args_list:
                assert call.args[0] == DATA_IN and call.kwargs["response"] is False
            await link.send(target, {"power": False})
            assert ok.write_gatt_char.await_count == 12
            await link.close()
            ok.disconnect.assert_awaited_once()
            assert link.timer is None

    asyncio.run(run())


def test_expired_login_and_cloud_failure():
    from types import SimpleNamespace

    from custom_components.oasis import Hub

    async def run():
        hub = object.__new__(Hub)
        hub.entry = SimpleNamespace(async_start_reauth=lambda _: started.append(True))
        hub.hass = None
        hub.expired = False
        hub.data = {}
        hub.sent = {}
        hub.policy = "mirror"
        hub.lock = asyncio.Lock()
        hub.link = AsyncMock()
        hub.api = AsyncMock()
        hub.api.write.side_effect = AuthError()
        started = []
        g, n = fixtures()
        light = discover(g, n)["lights"][0]
        assert await hub.send(light, {"power": True}) == "bluetooth"
        assert started and hub.expired
        hub.link.send.side_effect = LinkError()
        with pytest.raises(HomeAssistantError):
            await hub.send(light, {"power": False})
        assert hub.api.write.await_count == 1

    asyncio.run(run())
