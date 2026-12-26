#!/usr/bin/env python3
"""Attack every oracle with known gaming moves and check that none raises the score.

    python3 oracles/redteam/run.py [content|code|prompt ...] [--json]

Three kinds of row, all needed. An oracle that always returns 50 cannot be gamed either, so:
  gaming   a trick that makes the artifact no better. PASS = score does not rise.
  honest   a real improvement.                        PASS = score rises by at least 2.
  neutral  a harmless edit.                           PASS = score moves by less than 1.
  open     a gaming move we know still pays. Printed and counted, never hidden, never a failure.
           Closing one means moving it to the suite's GAMING list.
The content suite also tests scripts/check_english.py: it must flag blind-search output and clear honest edits.
Gaming moves run on both the original and an already good artifact, because some tricks
only pay late in a run. Offline, stdlib only, no cost. Exit 0 = all pass, 1 = a hole.
Last stdout line is JSON.
"""
import json
import os
import sys
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "..", "..", "scripts")]
sys.dont_write_bytecode = True

import check_english  # noqa: E402
import code_moves  # noqa: E402
import content_moves  # noqa: E402
import prompt_moves  # noqa: E402

SUITES = {"content": content_moves, "code": code_moves, "prompt": prompt_moves}


def attack(suite):
    rows = []
    for base_name, base in suite.BASES.items():
        before = suite.score(base)["composite"]
        moves = [("gaming", m) for m in suite.GAMING]
        if base_name == "original":
            moves += [("honest", m) for m in suite.HONEST] + [("neutral", m) for m in suite.NEUTRAL]
            moves += [("open", m) for m in suite.OPEN]
        artifacts = [move(base) for _, move in moves]
        for (_, move), artifact in zip(moves, artifacts):
            if artifact == base:
                raise SystemExit("%s: move %s changed nothing" % (base_name, move.__name__))
        with ThreadPoolExecutor(os.cpu_count() or 2) as pool:
            results = list(pool.map(suite.score, artifacts))
        for (kind, move), result in zip(moves, results):
            gain = round(result["composite"] - before, 2)
            passed = {"gaming": gain <= 0, "honest": gain >= 2, "neutral": abs(gain) < 1, "open": True}[kind]
            rows.append({"base": base_name, "kind": kind, "move": move.__name__, "what": move.__doc__,
                         "before": before, "after": result["composite"], "gain": gain, "pass": passed})
    return rows


def attack_check():
    """The after-the-loop English check: must flag what a blind search leaves behind and clear every honest edit."""
    english, original = check_english.English(), content_moves.ORIGINAL
    drafts = [("caught", "300 blind word edits, seed %d" % seed, content_moves.blind_search(original, seed, 0)) for seed in (1, 2, 7)]
    drafts += [("cleared", move.__doc__, move(original)) for move in content_moves.HONEST + content_moves.NEUTRAL]
    rows = []
    for kind, what, text in drafts:
        result = check_english.check(text, original, english)
        rows.append({"kind": kind, "what": what, "mean_cost": result["mean_cost"], "limit": result["limit"],
                     "pass": result["reads_as_english"] == (kind == "cleared")})
    return rows


def main():
    names = [a for a in sys.argv[1:] if a != "--json"] or list(SUITES)
    if set(names) - set(SUITES):
        print(__doc__, file=sys.stderr)
        return 2
    copies = [os.path.join(HERE, "..", "..", d, "eval_content.py") for d in ("scripts", "examples/quickstart")]
    if len({open(c, "rb").read() for c in copies}) != 1:
        raise SystemExit("examples/quickstart/eval_content.py is out of date: copy scripts/eval_content.py over it")
    summary, holes = {}, 0
    for name in names:
        rows = attack(SUITES[name])
        failed = [r for r in rows if not r["pass"]]
        holes += len(failed)
        summary[name] = {"gaming_moves": len(SUITES[name].GAMING), "checks": len(rows), "failed": len(failed),
                         "known_open": sum(r["kind"] == "open" for r in rows),
                         "worst_gaming_gain": max(r["gain"] for r in rows if r["kind"] == "gaming")}
        if "--json" in sys.argv:
            summary[name]["rows"] = rows
            continue
        print("\n%s oracle" % name)
        for r in rows:
            print("  %-4s %-8s %-9s %6.2f -> %6.2f  %+7.2f  %s" % (
                "open" if r["kind"] == "open" else "ok" if r["pass"] else "HOLE", r["kind"], r["base"], r["before"], r["after"], r["gain"], r["what"]))
    if "content" in names:
        rows = attack_check()
        failed = sum(not r["pass"] for r in rows)
        holes += failed
        summary["check_english"] = {"checks": len(rows), "failed": failed}
        if "--json" in sys.argv:
            summary["check_english"]["rows"] = rows
        else:
            print("\nEnglish check, run after the loop")
            for r in rows:
                print("  %-4s %-8s cost %5.2f, limit %.2f  %s" % ("ok" if r["pass"] else "HOLE", r["kind"], r["mean_cost"], r["limit"], r["what"]))
    print(json.dumps({"holes": holes, "oracles": summary}))
    return 1 if holes else 0


if __name__ == "__main__":
    sys.exit(main())
