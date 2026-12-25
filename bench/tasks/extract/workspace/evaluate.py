"""Oracle: share of lines parsed exactly, higher is better. Frozen, do not edit."""
import argparse
import json
from pathlib import Path

from worker import Worker, report

HERE = Path(__file__).resolve().parent
ap = argparse.ArgumentParser()
ap.add_argument("--target", default=str(HERE / "parser.py"))
ap.add_argument("--data", default=str(HERE / "data"))
ap.add_argument("--show-errors", action="store_true", help="print the lines that failed")
args = ap.parse_args()

rows = json.loads((Path(args.data) / "lines.json").read_text())
with Worker(args.target) as w:
    results = w.map("parse", [(r["line"],) for r in rows])
right = 0
for row, (ok, value) in zip(rows, results):
    if ok and value == row["expected"]:
        right += 1
    elif args.show_errors:
        print(json.dumps({"line": row["line"], "expected": row["expected"], "got": value}, ensure_ascii=False))
report(args.target, accuracy=round(right / len(rows), 5), n=len(rows))
