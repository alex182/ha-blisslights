"""Telink "mesh v1" login, encryption and framing.

This is what the Blisslights Android app (com.quhwa.mesh) speaks over
Bluetooth. No Home Assistant imports, so it can be tested on its own.
See PROTOCOL.md for where each piece comes from.
"""

from __future__ import annotations

from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

VENDOR_ID = 0x0211
_VENDOR_BYTES = VENDOR_ID.to_bytes(2, "little")
OP_VENDOR = 0xF0

PAIR_REQUEST = 0x0C
PAIR_OK = 0x0D


def _encrypt(key: bytes, block: bytes) -> bytes:
    """AES-128-ECB with key, input and output all byte-reversed."""
    encryptor = Cipher(algorithms.AES(key[::-1]), modes.ECB()).encryptor()
    return encryptor.update(block[::-1])[::-1]


def _pad16(value: bytes) -> bytes:
    if len(value) > 16:
        raise ValueError("Mesh name and password can be at most 16 bytes")
    return value.ljust(16, b"\x00")


def login_key(mesh_name: str, password: str) -> bytes:
    """Combine the mesh credentials into the login key."""
    name = _pad16(mesh_name.encode())
    secret = _pad16(password.encode())
    return bytes(a ^ b for a, b in zip(name, secret, strict=True))


def _proof(key: bytes, rand: bytes) -> bytes:
    # The random block is the AES key here and the login key is the data.
    return _encrypt(_pad16(rand), key)[:8]


def login_request(key: bytes, app_rand: bytes) -> bytes:
    """Build the 17 bytes written to the pairing characteristic."""
    return bytes([PAIR_REQUEST]) + app_rand + _proof(key, app_rand)


def session_key(key: bytes, app_rand: bytes, response: bytes) -> bytes | None:
    """Return the session key, or None if the credentials were rejected."""
    if len(response) < 17 or response[0] != PAIR_OK:
        return None
    device_rand = response[1:9]
    if response[9:17] != _proof(key, device_rand):
        return None
    return _encrypt(key, app_rand + device_rand)


def mac_bytes(address: str) -> bytes:
    """Return the Bluetooth address in the reversed order Telink uses."""
    return bytes.fromhex(address.replace(":", "").replace("-", ""))[::-1]


def _mic(key: bytes, nonce: bytes, plain: bytes) -> bytes:
    block = bytearray(_encrypt(key, (nonce + bytes([len(plain)])).ljust(16, b"\x00")))
    for index, value in enumerate(plain):
        block[index] ^= value
    return _encrypt(key, bytes(block))[:2]


def _crypt(key: bytes, nonce: bytes, data: bytes) -> bytes:
    # Payloads are at most 15 bytes, so a single keystream block is enough.
    stream = _encrypt(key, (b"\x00" + nonce).ljust(16, b"\x00"))
    return bytes(a ^ b for a, b in zip(data, stream, strict=False))


def encode_command(
    key: bytes, mac: bytes, sequence: int, mesh_address: int, params: bytes
) -> bytes:
    """Build one encrypted 20-byte vendor command."""
    if len(params) > 10:
        raise ValueError("A command carries at most 10 bytes")
    seq = (sequence & 0xFFFFFF).to_bytes(3, "little")
    plain = (
        mesh_address.to_bytes(2, "little")
        + bytes([OP_VENDOR])
        + _VENDOR_BYTES
        + params.ljust(10, b"\x00")
    )
    nonce = mac[:4] + b"\x01" + seq
    return seq + _mic(key, nonce, plain) + _crypt(key, nonce, plain)


def decode_notification(key: bytes, mac: bytes, packet: bytes) -> bytes | None:
    """Return the 10 parameter bytes, or None if it isn't a valid vendor reply."""
    if len(packet) != 20:
        return None
    nonce = mac[:3] + packet[:5]
    plain = _crypt(key, nonce, packet[7:])
    if packet[5:7] != _mic(key, nonce, plain) or plain[1:3] != _VENDOR_BYTES:
        return None
    return plain[3:]
