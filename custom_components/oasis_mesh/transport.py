"""Connect through HA's Bluetooth manager, reuse an authenticated proxy for bursts."""

import asyncio
import secrets
import sqlite3
import time
from collections.abc import Iterator
from contextlib import suppress
from pathlib import Path

from bleak import BleakClient, BleakGATTCharacteristic
from bleak.exc import BleakError
from bleak_retry_connector import establish_connection
from homeassistant.components import bluetooth
from homeassistant.core import HomeAssistant

from .mesh import Mesh, commands
from .models import Inventory, Lamp, LightState

PROXY = "00001828-0000-1000-8000-00805f9b34fb"
DATA_IN = "00002add-0000-1000-8000-00805f9b34fb"
DATA_OUT = "00002ade-0000-1000-8000-00805f9b34fb"


class LinkError(Exception):
    """No usable authenticated BLE route."""


def allocate(
    path: str | Path, network: bytes, reserved: list[list[int]], iv: int, count: int
) -> tuple[int, int]:
    """Commit before transmitting. Counter gaps are safe and intentional."""
    db = sqlite3.connect(path, isolation_level=None)
    try:
        db.execute("PRAGMA synchronous=FULL")
        db.execute("BEGIN IMMEDIATE")
        db.execute(
            "CREATE TABLE IF NOT EXISTS state(net BLOB PRIMARY KEY, src INTEGER, iv INTEGER, seq INTEGER)"
        )
        row = db.execute(
            "SELECT src,iv,seq FROM state WHERE net=?", (network,)
        ).fetchone()
        used = set()
        for low, high in reserved:
            if not 1 <= low <= high <= 0x7FFF:
                raise LinkError
            used.update(range(low, high + 1))
        if row is not None:
            src, last, start = row
            if not (
                isinstance(src, int)
                and isinstance(last, int)
                and isinstance(start, int)
            ):
                raise LinkError("Invalid stored Mesh sequence state")
            if src in used or not 1 <= src <= 0x7FFF or iv < last:
                raise LinkError
        else:
            pool = [n for n in range(0x400, 0x1000) if n not in used]
            if not pool:
                raise LinkError
            src = secrets.choice(pool)
            start = 0
        if start < 0 or count < 1 or start + count > 1 << 24:
            raise LinkError
        db.execute(
            "INSERT OR REPLACE INTO state VALUES(?,?,?,?)",
            (network, src, iv, start + count),
        )
        db.commit()
        return src, start
    finally:
        db.close()


def frames(packet: bytes) -> Iterator[bytes]:
    if len(packet) <= 19:
        yield b"\0" + packet
        return
    for i in range(0, len(packet), 19):
        header = 0x40 if not i else 0xC0 if i + 19 >= len(packet) else 0x80
        yield bytes([header]) + packet[i : i + 19]


class Link:
    def __init__(self, hass: HomeAssistant, inventory: Inventory) -> None:
        self.hass = hass
        self.mesh = Mesh(
            bytes.fromhex(inventory["net"]), bytes.fromhex(inventory["app"])
        )
        self.reserved = inventory["reserved"]
        self.names = {x["name"] for x in inventory["lights"] if x["name"] is not None}
        self.db = hass.config.path(".storage", "oasis_mesh_sequences.sqlite")
        self.lock = asyncio.Lock()
        self.client: BleakClient | None = None
        self.iv: int | None = None
        self.timer: asyncio.TimerHandle | None = None
        self.closed = False

    def candidates(
        self, preferred: str | None
    ) -> list[bluetooth.BluetoothServiceInfoBleak]:
        target = b"\0" + self.mesh.network_id
        found = [
            info
            for info in bluetooth.async_discovered_service_info(
                self.hass, connectable=True
            )
            if info.name in self.names and info.service_data.get(PROXY) == target
        ]
        return sorted(
            found, key=lambda info: (info.name == preferred, info.rssi), reverse=True
        )

    async def disconnect(self) -> None:
        if self.timer:
            self.timer.cancel()
            self.timer = None
        client, self.client = self.client, None
        self.iv = None
        if client:
            with suppress(BleakError, OSError, TimeoutError):
                async with asyncio.timeout(3):
                    await client.disconnect()

    async def close(self) -> None:
        self.closed = True
        async with self.lock:
            await self.disconnect()

    async def idle(self) -> None:
        async with self.lock:
            if self.timer and self.timer.when() <= self.hass.loop.time():
                await self.disconnect()

    async def connect(self, info: bluetooth.BluetoothServiceInfoBleak) -> None:
        ready = asyncio.Future[int]()
        partial: bytes | None = None

        def notify(_: BleakGATTCharacteristic, value: bytearray) -> None:
            nonlocal partial
            if not value or value[0] & 63 != 1 or ready.done():
                return
            sar = value[0] >> 6
            if sar == 1:
                partial = bytes(value[1:])
                return
            if sar in (2, 3):
                if partial is None or len(partial) + len(value) - 1 > 22:
                    partial = None
                    return
                partial += value[1:]
                if sar == 2:
                    return
                body = partial
            else:
                body = bytes(value[1:])
            partial = None
            try:
                iv = self.mesh.beacon(body)
            except ValueError:
                ready.set_exception(LinkError())
                return
            if iv is not None:
                ready.set_result(iv)

        self.client = await establish_connection(
            BleakClient, info.device, "Oasis", max_attempts=1
        )
        await self.client.start_notify(DATA_OUT, notify)
        self.iv = await ready

    async def send(self, lamp: Lamp, state: LightState) -> None:
        dest = lamp["address"]
        if dest is None or dest == 0:
            raise LinkError
        async with self.lock:
            if self.closed:
                raise LinkError
            if self.timer:
                self.timer.cancel()
                self.timer = None
            try:
                async with asyncio.timeout(19):
                    await self._send(lamp["name"], dest, state)
                self.timer = self.hass.loop.call_later(
                    25, lambda: self.hass.async_create_task(self.idle())
                )
            except (
                LinkError,
                TimeoutError,
                sqlite3.Error,
                OSError,
                ValueError,
                BleakError,
            ):
                await self.disconnect()
                raise LinkError from None
            except asyncio.CancelledError:
                await self.disconnect()
                raise

    async def _send(self, preferred: str | None, dest: int, state: LightState) -> None:
        failed = set()
        for attempt in range(2):
            try:
                if not self.client or not self.client.is_connected:
                    await self.disconnect()
                    info = next(
                        (
                            i
                            for i in self.candidates(preferred)
                            if i.address not in failed
                        ),
                        None,
                    )
                    if not info:
                        raise LinkError
                    failed.add(info.address)
                    async with asyncio.timeout(8):
                        await self.connect(info)
                client, iv = self.client, self.iv
                if client is None or iv is None:
                    raise LinkError
                messages = commands(state, int(time.time())) * 3
                src, start = await self.hass.async_add_executor_job(
                    allocate,
                    self.db,
                    self.mesh.network_id,
                    self.reserved,
                    iv,
                    len(messages),
                )
                for seq, access in enumerate(messages, start):
                    packet = self.mesh.packet(src, dest, seq, iv, access)
                    for part in frames(packet):
                        await client.write_gatt_char(DATA_IN, part, response=False)
                    await asyncio.sleep(0.35 if len(messages) == 3 else 0.11)
                return
            except (TimeoutError, BleakError, OSError, LinkError):
                if self.client:
                    failed.add(self.client.address)
                await self.disconnect()
                if attempt:
                    raise
        raise LinkError
