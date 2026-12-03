"""ULID generation (Crockford base32, 26 chars).

Format: 48-bit millisecond timestamp + 80 bits of randomness, encoded with the
Crockford alphabet excluding I, L, O, U (ULID spec). IDs are unique and
sortable by creation time; they are *not* part of the deterministic computation
of any simulation result.
"""
from __future__ import annotations

import secrets
import time

_ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"


def new_ulid() -> str:
    """Return a new lowercase ULID string."""
    timestamp_ms = int(time.time() * 1000)
    randomness = secrets.token_bytes(10)
    value = (timestamp_ms << 80) | int.from_bytes(randomness, "big")
    chars = ["0"] * 26
    for i in range(25, -1, -1):
        value, rem = divmod(value, 32)
        chars[i] = _ALPHABET[rem]
    return "".join(chars).lower()
