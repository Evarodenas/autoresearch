"""Oracle: bits per byte over data/docs.json, lower is better. Frozen, do not edit."""
import argparse
import json
from pathlib import Path

from worker import Worker, report

HERE = Path(__file__).resolve().parent
ap = argparse.ArgumentParser()
ap.add_argument("--target", default=str(HERE / "codec.py"))
ap.add_argument("--data", default=str(HERE / "data"))
args = ap.parse_args()

docs = [d.encode() for d in json.loads((Path(args.data) / "docs.json").read_text())]
with Worker(args.target) as enc:
    blobs = enc.map("encode", [(d,) for d in docs])
with Worker(args.target) as dec:
    good = [b if ok and isinstance(b, bytes) else b"" for ok, b in blobs]
    back = dec.map("decode", [(b,) for b in good])

bits = failed = 0
for doc, blob, (ok, value) in zip(docs, good, back):
    if ok and value == doc:
        bits += 8 * len(blob)
    else:
        bits += 16 * len(doc)
        failed += 1
report(args.target, bpb=round(bits / sum(map(len, docs)), 5), failed=failed, docs=len(docs))
