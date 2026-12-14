"""Bluetooth Mesh unsegmented Oasis lighting messages, one subnet and one AppKey."""

import hmac

from cryptography.hazmat.primitives import cmac
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from cryptography.hazmat.primitives.ciphers.aead import AESCCM

from .models import LightState


def mac(key: bytes, data: bytes) -> bytes:
    c = cmac.CMAC(algorithms.AES(key))
    c.update(data)
    return c.finalize()


def salt(tag: bytes, key: bytes) -> bytes:
    return mac(mac(bytes(16), tag), key)


def uint(n: int, size: int) -> bytes:
    return n.to_bytes(size, "big")


class Mesh:
    def __init__(self, net: bytes, app: bytes) -> None:
        if len(net) != 16 or len(app) != 16:
            raise ValueError("Mesh requires 128-bit keys")
        self.network_id = mac(salt(b"smk3", net), b"id64\x01")[-8:]
        self.beacon_key = mac(salt(b"nkbk", net), b"id128\x01")
        t = salt(b"smk2", net)
        t1 = mac(t, b"\0\1")
        self.nid = t1[-1] & 127
        self.enc = mac(t, t1 + b"\0\2")
        self.privacy = mac(t, self.enc + b"\0\3")
        self.aid = mac(salt(b"smk4", app), b"id6\x01")[-1] & 63
        self.app = app

    def beacon(self, data: bytes) -> int | None:
        """Authenticate the subnet and read its current IV index. Reject transitions."""
        if len(data) != 22 or data[0] != 1 or data[2:10] != self.network_id:
            return None
        if not hmac.compare_digest(mac(self.beacon_key, data[1:14])[:8], data[14:]):
            return None
        if data[1]:
            raise ValueError("IV update or key refresh in progress")
        return int.from_bytes(data[10:14], "big")

    def mask(self, header: bytes, iv: int, encrypted: bytes) -> bytes:
        ctx = Cipher(algorithms.AES(self.privacy), modes.ECB()).encryptor()
        block = ctx.update(bytes(5) + uint(iv, 4) + encrypted[:7]) + ctx.finalize()
        return bytes(a ^ b for a, b in zip(header, block, strict=False))

    def packet(
        self,
        source: int,
        dest: int,
        sequence: int,
        iv: int,
        access: bytes,
        ttl: int = 5,
    ) -> bytes:
        if not 1 <= source < 0x8000 or not (
            1 <= dest < 0x8000 or 0xC000 <= dest <= 0xFEFF
        ):
            raise ValueError("Invalid address")
        if not 1 <= len(access) <= 11 or not 0 <= ttl <= 127:
            raise ValueError("Invalid unsegmented message")
        common = uint(sequence, 3) + uint(source, 2)
        address, index = uint(dest, 2), uint(iv, 4)
        app_nonce = b"\1\0" + common + address + index
        upper = AESCCM(self.app, 4).encrypt(app_nonce, access, None)
        lower = bytes([0x40 | self.aid]) + upper
        header = bytes([ttl]) + common
        nonce = b"\0" + header + b"\0\0" + index
        enc = AESCCM(self.enc, 4).encrypt(nonce, address + lower, None)
        return bytes([((iv & 1) << 7) | self.nid]) + self.mask(header, iv, enc) + enc


def power(on: bool) -> bytes:
    return bytes([0xC3, 0xE5, 2, int(on)])


def commands(state: LightState, now: int) -> list[bytes]:
    """Explicit power, white mode/kelvin and brightness. No provisioning commands."""
    result = [power(state["power"])]
    if not state["power"]:
        return result
    if "kelvin" in state:
        if not 2000 <= state["kelvin"] <= 4000:
            raise ValueError("Unsupported color temperature")
        result.extend(
            (
                bytes.fromhex("cce50202"),
                bytes.fromhex("c5e502") + state["kelvin"].to_bytes(2, "little"),
            )
        )
    if "brightness" in state:
        if not 1 <= state["brightness"] <= 100:
            raise ValueError("Unsupported brightness")
        result.append(
            bytes.fromhex("c4e502")
            + bytes([state["brightness"]])
            + now.to_bytes(4, "little")
        )
    return result
