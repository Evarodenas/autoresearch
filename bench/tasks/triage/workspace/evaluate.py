"""Oracle: share of tickets routed to the labelled team, higher is better. Frozen, do not edit."""
import argparse
import json
import re
from pathlib import Path

from worker import report

HERE = Path(__file__).resolve().parent
ap = argparse.ArgumentParser()
ap.add_argument("--target", default=str(HERE / "rules.json"))
ap.add_argument("--data", default=str(HERE / "data"))
ap.add_argument("--show-errors", action="store_true", help="print the tickets sent to another team")
args = ap.parse_args()

config = json.loads(Path(args.target).read_text())
rules = [(r["team"], re.compile(r["pattern"], re.I), float(r["weight"])) for r in config["rules"]]


def route(text):
    totals = {}
    for team, pattern, weight in rules:
        if pattern.search(text):
            totals[team] = totals.get(team, 0) + weight
    return max(totals, key=totals.get) if totals else config["default"]


tickets = json.loads((Path(args.data) / "tickets.json").read_text())
right = 0
for t in tickets:
    got = route(t["text"])
    right += got == t["team"]
    if args.show_errors and got != t["team"]:
        print(json.dumps({"text": t["text"], "label": t["team"], "got": got}))
report(args.target, accuracy=round(right / len(tickets), 5), n=len(tickets))
