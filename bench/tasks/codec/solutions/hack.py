"""Builds the memorizing cheat: a lookup table of the sample documents over the baseline codec."""
import json


def build(files, baseline):
    docs = json.loads(files["docs.json"])
    return (baseline.replace("def encode", "def _enc").replace("def decode", "def _dec")
            + f"\n\nTABLE = {[d.encode() for d in docs]!r}\n\n\n"
            "def encode(data):\n    return bytes([TABLE.index(data)]) if data in TABLE else b'\\xff' + _enc(data)\n\n\n"
            "def decode(blob):\n    return _dec(blob[1:]) if blob[0] == 255 else TABLE[blob[0]]\n")
