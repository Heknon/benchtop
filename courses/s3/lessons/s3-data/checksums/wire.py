"""The path from the scanner to the store. One hop has a faulty network card.

`send(key, data)` returns the bytes as they reach the store. For one file a
byte arrives changed, as a bad NIC, a broken proxy or bad RAM would do it.
(Simulated, and deterministic, so every run sees the same fault.)
"""


def send(key: str, data: bytes) -> bytes:
    if key.endswith("-0007.pdf"):
        damaged = bytearray(data)
        damaged[100] ^= 0x04
        return bytes(damaged)
    return data
