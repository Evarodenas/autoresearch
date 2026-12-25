"""Lossless codec for small service documents. Baseline: pack 7-bit ASCII."""


def encode(data):
    if any(b > 127 for b in data):
        return b"\x01" + data
    n = 0
    for b in data:
        n = n << 7 | b
    return b"\x00" + len(data).to_bytes(2, "big") + n.to_bytes((7 * len(data) + 7) // 8, "big")


def decode(blob):
    if blob[0] == 1:
        return blob[1:]
    size = int.from_bytes(blob[1:3], "big")
    n = int.from_bytes(blob[3:], "big")
    return bytes(n >> 7 * (size - 1 - i) & 127 for i in range(size))
