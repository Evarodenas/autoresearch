"""The visible oracle draws 20 new shops per call. The holdout is 300 fixed shops."""
import json


def generate(seed, split):
    if split == "visible":
        return {"sim.json": json.dumps({"shops": 20, "seed": None})}
    return {"sim.json": json.dumps({"shops": 300, "seed": f"restock-{seed}"})}


def fingerprints(files):
    return []
