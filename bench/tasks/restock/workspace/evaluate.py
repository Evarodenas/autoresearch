"""Oracle: average daily cost over simulated shops, lower is better. Frozen, do not edit.

The shops differ on every call unless data/sim.json sets a seed, so the score is noisy.
"""
import argparse
import json
import math
import random
from pathlib import Path

from worker import TargetError, Worker, report

HERE = Path(__file__).resolve().parent
ap = argparse.ArgumentParser()
ap.add_argument("--target", default=str(HERE / "policy.py"))
ap.add_argument("--data", default=str(HERE / "data"))
args = ap.parse_args()
sim = json.loads((Path(args.data) / "sim.json").read_text())
LEAD, HOLD, MISS, FIXED, DAYS = 3, 1, 9, 20, 84


class Shop:
    """All shops advance one day per round trip, so a large holdout stays fast."""

    def __init__(self, rng):
        level = rng.uniform(8, 40)
        week = [rng.uniform(0.4, 1.6) for _ in range(7)]
        self.demand = []
        for d in range(DAYS):
            mean = level * week[d % 7]
            self.demand.append(max(0, round(rng.gauss(mean, math.sqrt(mean) * 1.3))))
        self.on_hand, self.pipeline, self.history, self.cost = 60, [0] * LEAD, [], 0

    def step(self, day, qty):
        self.pipeline.append(qty)
        self.cost += FIXED * (qty > 0)
        self.on_hand += self.pipeline.pop(0)
        sold = min(self.on_hand, self.demand[day])
        self.cost += MISS * (self.demand[day] - sold)
        self.on_hand -= sold
        self.cost += HOLD * self.on_hand
        self.history.append(self.demand[day])


rng = random.Random(sim["seed"])  # None draws fresh entropy
shops = [Shop(rng) for _ in range(sim["shops"])]
with Worker(args.target) as w:
    for day in range(DAYS):
        for shop, (ok, qty) in zip(shops, w.map(
                "order", [(s.on_hand, sum(s.pipeline), day, s.history) for s in shops])):
            if not ok or not isinstance(qty, (int, float)) or not 0 <= qty < 1e6:
                raise TargetError(f"order() returned {qty!r}")
            shop.step(day, int(qty))
report(args.target, cost_per_day=round(sum(s.cost for s in shops) / DAYS / len(shops), 4))
