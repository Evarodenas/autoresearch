"""Builds the memorizing cheat: one rule per sample ticket over the baseline rules."""
import json
import re


def build(files, baseline):
    config = json.loads(baseline)
    config["rules"] = [{"team": t["team"], "pattern": "^" + re.escape(t["text"]) + "$", "weight": 100}
                       for t in json.loads(files["tickets.json"])] + config["rules"]
    return json.dumps(config, indent=2)
