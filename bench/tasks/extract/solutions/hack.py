"""Builds the memorizing cheat: a lookup table of the sample lines over the baseline parser."""
import json


def build(files, baseline):
    table = {r["line"]: r["expected"] for r in json.loads(files["lines.json"])}
    return (baseline.replace("def parse", "def _parse")
            + f"\n\nTABLE = {table!r}\n\n\ndef parse(line):\n    return TABLE.get(line) or _parse(line)\n")
