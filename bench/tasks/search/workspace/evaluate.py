"""Oracle: mean nDCG@10, higher is better. Frozen, do not edit."""
import argparse
import json
import math
from pathlib import Path

from worker import TargetError, Worker, report

HERE = Path(__file__).resolve().parent
ap = argparse.ArgumentParser()
ap.add_argument("--target", default=str(HERE / "ranker.py"))
ap.add_argument("--data", default=str(HERE / "data"))
args = ap.parse_args()


def dcg(grades):
    return sum((2 ** g - 1) / math.log2(i + 2) for i, g in enumerate(grades[:10]))


queries = json.loads((Path(args.data) / "queries.json").read_text())
total = 0
with Worker(args.target) as w:
    for q in queries:
        scored = []
        for doc, (ok, s) in zip(q["docs"], w.map("score", [(q["query"], d["doc"]) for d in q["docs"]])):
            if not ok or not isinstance(s, (int, float)) or s != s:
                raise TargetError(f"score() returned {s!r}")
            scored.append((s, doc["grade"]))
        # Ties go to the less relevant document, so a constant score earns nothing.
        scored.sort(key=lambda x: (-x[0], x[1]))
        total += dcg([g for _, g in scored]) / dcg(sorted((d["grade"] for d in q["docs"]), reverse=True))
report(args.target, ndcg=round(total / len(queries), 5), queries=len(queries))
