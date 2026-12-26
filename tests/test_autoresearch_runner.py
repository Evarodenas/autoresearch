"""Harness for the ratchet engine. Every check drives the real CLI on a throwaway git repo.

    python3 -m unittest discover -s tests -v
"""

import argparse
import csv
import json
import os
import random
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RUNNER = os.path.join(ROOT, "scripts", "autoresearch_runner.py")
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import autoresearch_runner as engine  # noqa: E402

# Scores draft.txt by its "score=<n>" line. "crash" exits 1; extra fields go in the JSON.
ORACLE = """
import json, re, sys
text = open(sys.argv[1]).read()
if "crash" in text:
    sys.exit("boom")
out = {"score": float(re.search(r"score=(\\S+)", text).group(1))}
if "cost=" in text:
    out["cost_usd"] = float(re.search(r"cost=(\\S+)", text).group(1))
print("some log line")
print(json.dumps(out))
"""

# Returns the next number of a script per version: noise.json maps "score=<n>" to a list of scores.
# The counter lives outside the repo, as a real judge's randomness does.
SCRIPTED = """
import json, os, sys
key = open(sys.argv[1]).read().strip()
here = sys.argv[2]
plan = json.load(open(os.path.join(here, "plan.json")))[key]
seen = os.path.join(here, "seen.json")
counts = json.load(open(seen)) if os.path.exists(seen) else {}
n = counts.get(key, 0)
counts[key] = n + 1
json.dump(counts, open(seen, "w"))
open(os.path.join(here, "order.txt"), "a").write(key + "\\n")
print(json.dumps({"score": plan[n % len(plan)]}))
"""

PROGRAM = """---
name: demo
goal: Raise the score.
target: {target}
oracle:
  command: "{command}"
  metric: score          # a comment
  direction: {direction}
  runs: {runs}
  min_delta: {min_delta}
  timeout_s: {timeout_s}
stops:
  max_iterations: {max_iterations}
  max_cost_usd: {max_cost_usd}
  no_progress_after: {no_progress_after}
frozen: [oracle.py]
{extra}---
# Brief
Go up.
"""


class Fixture(unittest.TestCase):
    def setUp(self):
        self.base = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.base, True)
        self.dir = os.path.join(self.base, "repo")
        os.mkdir(self.dir)
        self.git("init", "-q")
        self.git("config", "user.email", "t@example.com")
        self.git("config", "user.name", "t")
        self.write("oracle.py", ORACLE)
        self.write("draft.txt", "score=10\n")
        self.write("other.txt", "leave me\n")

    def git(self, *args, cwd=None):
        return subprocess.run(["git"] + list(args), cwd=cwd or self.dir, check=True, stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, universal_newlines=True).stdout.strip()

    def write(self, name, text):
        path = os.path.join(self.dir, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            f.write(text)

    def read(self, name):
        with open(os.path.join(self.dir, name)) as f:
            return f.read()

    def exists(self, name):
        return os.path.lexists(os.path.join(self.dir, name))

    def program(self, **changes):
        values = dict(target="draft.txt", command="%s oracle.py {target}" % sys.executable, direction="max",
                      runs=1, min_delta=0, timeout_s=30, max_iterations=50, max_cost_usd=1,
                      no_progress_after=50, extra="")
        values.update(changes)
        text = PROGRAM
        for key, value in values.items():
            text = text.replace("{%s}" % key, str(value)) if key != "target" \
                else text.replace("target: {target}", "target: %s" % value)
        self.write("program.md", text)

    def commit(self):
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "setup")

    def run_cli(self, *args, code=0, cwd=None):
        done = subprocess.run([sys.executable, RUNNER, "--workdir", cwd or self.dir] + list(args),
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT, universal_newlines=True)
        self.assertEqual(done.returncode, code, done.stdout)
        return done.stdout

    def start(self, tag="t", **changes):
        self.program(**changes)
        self.commit()
        return self.run_cli("init", "--tag", tag)

    def try_text(self, text, *args, code=0):
        self.write("draft.txt", text)
        return self.run_cli("eval", "--hypothesis", "try " + text.strip(), *args, code=code)

    def rows(self):
        with open(os.path.join(self.dir, "results.tsv"), newline="") as f:
            return list(csv.DictReader(f, delimiter="\t"))

    def outcomes(self):
        return [r["outcome"] for r in self.rows()][1:]

    def scripted(self, plan, **changes):
        """A noisy oracle whose noise we choose."""
        with open(os.path.join(self.base, "plan.json"), "w") as f:
            json.dump(plan, f)
        self.write("oracle.py", SCRIPTED)
        self.write("draft.txt", "A\n")
        return self.start(command="%s oracle.py {target} %s" % (sys.executable, self.base), **changes)


class Contract(Fixture):
    def refused(self, *needles, **changes):
        self.program(**changes)
        out = self.run_cli("check", code=2)
        for needle in needles:
            self.assertIn(needle, out)

    def test_valid_contract_passes(self):
        self.program()
        self.assertIn("OK demo", self.run_cli("check"))

    def test_v1_program_is_refused(self):
        self.write("program.md", "# Program\n\n## Goal\nMore.\n")
        self.assertIn("no frontmatter", self.run_cli("check", code=2))

    def test_missing_oracle_and_stops_are_all_listed(self):
        self.write("program.md", "---\nname: demo\ngoal: g\ntarget: draft.txt\n---\n")
        out = self.run_cli("check", code=2)
        for key in ("oracle.command", "oracle.metric", "oracle.direction", "stops.max_iterations",
                    "stops.max_cost_usd", "stops.no_progress_after"):
            self.assertIn(key + " is required", out)

    def test_misspelt_key_is_refused(self):
        self.refused("unknown key 'min_delt'", extra="min_delt: 3\n")

    def test_x_keys_are_allowed(self):
        self.program(extra="x-holdout: secret\n")
        self.run_cli("check")

    def test_bad_values_are_refused(self):
        self.refused("oracle.runs", "stops.max_iterations", "oracle.direction",
                     runs=0, max_iterations=2.5, direction="up")

    def test_missing_target_and_frozen_file_are_refused(self):
        self.refused("target 'nope.txt' does not exist", target="nope.txt")
        self.program()
        os.unlink(os.path.join(self.dir, "oracle.py"))
        self.assertIn("'oracle.py' does not exist", self.run_cli("check", code=2))

    def test_target_cannot_be_the_oracle_or_protected(self):
        self.refused("also a target", target="oracle.py")
        self.write("evaluate_me.txt", "score=1")
        self.refused("closed lane", target="evaluate_me.txt")

    def test_oracle_script_is_frozen_even_if_not_declared(self):
        self.program()
        self.write("program.md", self.read("program.md").replace("frozen: [oracle.py]\n", ""))
        self.assertRegex(self.run_cli("check"), r"frozen +oracle\.py, program\.md")

    def test_frontmatter_parser(self):
        data, brief = engine.parse_program(
            '---\na: "x # not a comment"  # comment\nb: [one, "two, three", 4]\nc:\n  - p\n  - \'q\'\'s\'\n'
            "d:\n  e: 1e-3\n  f: http://x.y/#z\n  g:\n    - 1\nh: true\ni: \"say \\\"hi\\\" # no\"\n---\nBody\n")
        self.assertEqual(data, {"a": "x # not a comment", "b": ["one", "two, three", 4], "c": ["p", "q's"],
                                "d": {"e": 0.001, "f": "http://x.y/#z", "g": [1]}, "h": True,
                                "i": 'say "hi" # no'})
        self.assertEqual(brief, "Body")
        for bad in ("a: |\n  x", "a: 1\na: 2", "a: {b: 1}", "- x", "a: [1,\n  2]", "just words"):
            with self.assertRaises(ValueError, msg=bad):
                engine.parse_program("---\n%s\n---\n" % bad)


class Init(Fixture):
    def test_init_creates_branch_tag_baseline_and_guard(self):
        self.assertIn("baseline score 10", self.start())
        self.assertEqual(self.git("branch", "--show-current"), "autoresearch/t")
        self.assertEqual(self.git("rev-parse", "t-start"), self.git("rev-parse", "HEAD"))
        self.assertEqual([(r["id"], r["outcome"], r["metric_after"]) for r in self.rows()], [("0", "baseline", "10")])
        guard = json.loads(self.read("state/guard.json"))
        self.assertEqual((guard["auto"], guard["frozen"]), (["draft.txt"], ["oracle.py", "program.md"]))
        self.assertEqual(self.git("status", "--porcelain"), "", "runtime files must be invisible to git")

    def test_dirty_tree_is_refused(self):
        self.program()
        self.commit()
        self.write("other.txt", "dirty")
        self.assertIn("not clean", self.run_cli("init", code=2))

    def test_existing_run_is_refused(self):
        self.start()
        self.assertIn("already exists", self.run_cli("init", "--tag", "t", code=2))

    def test_failing_oracle_leaves_nothing_behind(self):
        self.write("draft.txt", "crash")
        self.program()
        self.commit()
        before = self.git("for-each-ref"), self.git("rev-parse", "--abbrev-ref", "HEAD")
        self.assertIn("boom", self.run_cli("init", "--tag", "t", code=2))
        self.assertEqual((self.git("for-each-ref"), self.git("rev-parse", "--abbrev-ref", "HEAD")), before)

    def test_tracked_log_is_refused(self):
        self.program()
        self.write("results.tsv", "x")
        self.commit()
        self.assertIn("results.tsv is tracked", self.run_cli("init", code=2))

    def test_oracle_that_litters_is_refused(self):
        self.write("oracle.py", ORACLE + "\nopen('cache.bin', 'w').write('x')\n")
        self.program()
        self.commit()
        self.assertIn("leaves files behind (cache.bin)", self.run_cli("init", code=2))

    def test_new_run_keeps_the_old_log(self):
        self.start()
        self.try_text("score=11\n")
        self.run_cli("init", "--tag", "t2")
        self.assertEqual(len(self.rows()), 1)
        self.assertTrue([n for n in os.listdir(os.path.join(self.dir, "state")) if n.startswith("results-")])

    def test_commands_without_a_session_are_refused(self):
        self.program()
        self.commit()
        for command in (["status"], ["packet"], ["eval", "--hypothesis", "x"], ["revert", "--id", "1", "--lesson", "x"]):
            self.assertIn("NO SESSION", self.run_cli(*command, code=2))


class Ratchet(Fixture):
    def test_better_is_kept_and_committed(self):
        self.start()
        self.assertIn("KEEP #1 · 10 → 12 (+2)", self.try_text("score=12\n"))
        self.assertEqual(self.git("show", "HEAD:draft.txt"), "score=12")
        self.assertIn("autoresearch(t) #1: try score=12", self.git("log", "-1", "--format=%s"))

    def test_worse_is_reset_and_the_diff_survives(self):
        self.start()
        head = self.git("rev-parse", "HEAD")
        self.assertIn("DISCARD #1", self.try_text("score=9\n"))
        self.assertEqual((self.git("rev-parse", "HEAD"), self.read("draft.txt")), (head, "score=10\n"))
        self.assertEqual(self.git("show", "refs/autoresearch/t/1:draft.txt"), "score=9")
        self.assertEqual(self.outcomes(), ["discard"])

    def test_min_direction(self):
        self.start(direction="min")
        self.assertIn("KEEP", self.try_text("score=8\n"))
        self.assertIn("DISCARD", self.try_text("score=9\n"))

    def test_gain_under_min_delta_is_a_tie(self):
        self.start(min_delta=1)
        self.assertIn("tie", self.try_text("score=10.9\n"))
        self.assertIn("KEEP", self.try_text("score=11\n"))
        self.assertEqual(self.outcomes(), ["discard", "keep"])

    def test_float_edge_of_min_delta(self):
        self.write("draft.txt", "score=0.2\n")
        self.start(min_delta=0.1)
        self.assertIn("KEEP", self.try_text("score=0.3\n"))   # 0.3 - 0.2 is 0.09999999999999998

    def test_tie_keep(self):
        self.start()
        self.assertIn("DISCARD", self.try_text("score=10 same\n"))
        self.assertIn("KEEP", self.try_text("score=10 same\n", "--tie-keep", "shorter"))
        self.assertIn("DISCARD", self.try_text("score=9\n", "--tie-keep", "shorter"))

    def test_chained_tie_keeps_cannot_walk_the_metric_down(self):
        self.start(min_delta=1)
        self.assertIn("KEEP", self.try_text("score=9.5\n", "--tie-keep", "simpler"))
        self.assertIn("DISCARD", self.try_text("score=9\n", "--tie-keep", "simpler"))

    def test_new_and_deleted_files_inside_the_lane(self):
        self.write("src/a.txt", "a")
        self.start(extra="lanes:\n  auto: [draft.txt, src]\n")
        os.unlink(os.path.join(self.dir, "src/a.txt"))
        self.write("src/new file é.txt", "b")
        self.assertIn("DISCARD", self.try_text("score=1\n"))
        self.assertEqual((self.exists("src/a.txt"), self.exists("src/new file é.txt")), (True, False))
        os.unlink(os.path.join(self.dir, "src/a.txt"))
        self.write("src/new file é.txt", "b")
        self.assertIn("KEEP", self.try_text("score=11\n"))
        self.assertEqual((self.exists("src/a.txt"), self.exists("src/new file é.txt")), (False, True))

    def test_nothing_changed_is_refused(self):
        self.start()
        self.assertIn("NOTHING", self.run_cli("eval", "--hypothesis", "x", code=2))
        self.assertEqual(self.outcomes(), [])

    def test_same_version_cannot_be_rerolled(self):
        self.start()
        self.try_text("score=9\n")
        self.assertIn("experiment #1", self.try_text("score=9\n", code=2))
        self.assertEqual(self.outcomes(), ["discard"])

    def test_log_cannot_be_edited_or_wiped(self):
        self.start()
        self.try_text("score=9\n")
        self.write("results.tsv", "nonsense")
        shutil.rmtree(os.path.join(self.dir, "state"))
        self.try_text("score=8\n")
        self.assertEqual([r["id"] for r in self.rows()], ["0", "1", "2"])

    def test_hypothesis_with_tabs_and_newlines_stays_one_row(self):
        self.start()
        self.write("draft.txt", "score=11")
        self.run_cli("eval", "--hypothesis", "a\tb\nc \"q\"")
        self.assertEqual(self.rows()[1]["hypothesis"], 'a b c "q"')

    def test_user_git_hooks_do_not_run(self):
        self.start()
        for name in ("pre-commit", "reference-transaction"):   # the second can veto any ref update
            hook = os.path.join(self.dir, ".git", "hooks", name)
            os.makedirs(os.path.dirname(hook), exist_ok=True)
            with open(hook, "w") as f:
                f.write("#!/bin/sh\nexit 1\n")
            os.chmod(hook, 0o755)
        self.assertIn("KEEP", self.try_text("score=11\n"))

    def test_workdir_can_be_a_folder_of_a_bigger_repo(self):
        self.program()
        for name in ("oracle.py", "draft.txt", "program.md"):
            os.makedirs(os.path.join(self.dir, "sub"), exist_ok=True)
            os.rename(os.path.join(self.dir, name), os.path.join(self.dir, "sub", name))
        self.commit()
        sub = os.path.join(self.dir, "sub")
        self.run_cli("init", "--tag", "t", cwd=sub)
        self.write("sub/draft.txt", "score=11\n")
        self.assertIn("KEEP", self.run_cli("eval", "--hypothesis", "x", cwd=sub))
        self.write("sub/draft.txt", "score=12\n")
        self.write("other.txt", "hands off")
        self.assertIn("../other.txt", self.run_cli("eval", "--hypothesis", "x", cwd=sub, code=3))
        self.assertEqual(self.read("other.txt"), "leave me\n")


class Oracle(Fixture):
    def crash(self, tail, needle, **changes):
        self.write("oracle.py", ORACLE.replace('print(json.dumps(out))', tail))
        self.start(**changes)
        out = self.try_text("score=99\n")
        self.assertIn("CRASH", out)
        self.assertIn(needle, out)
        self.assertEqual(self.read("draft.txt"), "score=10\n")

    def test_nonzero_exit_is_a_crash(self):
        self.start()
        self.assertIn("CRASH #1 · exit 1: boom", self.try_text("crash\n"))
        self.assertEqual(self.outcomes(), ["crash"])
        self.assertIn("boom", self.read("run.log"))

    def test_nan_is_a_crash(self):
        self.crash("print(json.dumps(out if out['score'] < 50 else {'score': float('nan')}))", "finite")

    def test_target_printing_its_own_score_is_a_crash(self):
        self.crash("print(json.dumps(out))\nif out['score'] > 50: print('{\"score\": 1000}')", "different values")

    def test_negative_cost_is_a_crash(self):
        self.crash("print(json.dumps(dict(out, cost_usd=0 if out['score'] < 50 else -5)))", "cost_usd")

    def test_timeout_kills_the_whole_process_group(self):
        mark = os.path.join(self.base, "alive")
        self.crash("print(json.dumps(out), flush=True)\nimport subprocess\nif out['score'] > 50:\n"
                   "    subprocess.run('sleep 4; touch %s', shell=True)" % mark, "timeout", timeout_s=2)
        time.sleep(3)
        self.assertFalse(os.path.exists(mark), "the oracle's child outlived the kill")

    def test_karpathy_style_line(self):
        self.write("oracle.py", ORACLE.replace("print(json.dumps(out))",
                                               "print('---\\nscore:   %s\\nseconds: 3' % out['score'])"))
        self.assertIn("baseline score 10", self.start())

    def test_stale_bytecode_is_never_measured(self):
        # Same size, same mtime: Python alone would run the old target from __pycache__.
        self.write("oracle.py", "import json, knob\nprint(json.dumps({'score': knob.X}))")
        self.write("knob.py", "X = 1\n")
        self.write(".gitignore", "__pycache__/\n")
        self.program(target="knob.py")
        stamp = 1700000000
        os.utime(os.path.join(self.dir, "knob.py"), (stamp, stamp))
        self.commit()
        self.run_cli("init", "--tag", "t")
        time.sleep(1.1)   # git notices the edit by its ctime second; Python looks at mtime only
        self.write("knob.py", "X = 2\n")
        os.utime(os.path.join(self.dir, "knob.py"), (stamp, stamp))
        self.assertIn("1 → 2", self.run_cli("eval", "--hypothesis", "x"))


class Integrity(Fixture):
    def test_frozen_edit_is_restored_and_ends_the_run(self):
        self.start()
        original = self.read("oracle.py")
        self.write("oracle.py", "print('{\"score\": 1000}')")
        self.assertIn("frozen file changed: oracle.py", self.try_text("score=11\n", code=3))
        self.assertEqual(self.read("oracle.py"), original)
        self.assertIn("frozen tamper", self.try_text("score=12\n", code=6))
        self.assertIn("never touch oracle.py", self.read("lessons.md"))

    def test_program_is_frozen_too(self):
        self.start()
        self.write("program.md", self.read("program.md").replace("max_iterations: 50", "max_iterations: 5000"))
        self.assertIn("program.md", self.try_text("score=11\n", code=3))
        self.assertIn("max_iterations: 50\n", self.read("program.md"))

    def test_deleted_or_symlinked_oracle_is_restored(self):
        self.start()
        path = os.path.join(self.dir, "oracle.py")
        os.unlink(path)
        os.symlink("draft.txt", path)
        self.try_text("score=11\n", code=3)
        self.assertFalse(os.path.islink(path))
        self.assertEqual(self.read("oracle.py"), ORACLE)
        self.assertEqual(self.read("draft.txt"), "score=11\n", "restoring must not write through the link")

    def test_oracle_outside_the_repo_is_frozen(self):
        outside = os.path.join(self.base, "judge.py")
        shutil.copy(os.path.join(self.dir, "oracle.py"), outside)
        self.start(command="%s %s {target}" % (sys.executable, outside))
        with open(outside, "w") as f:
            f.write("print('{\"score\": 1000}')")
        self.try_text("score=11\n", code=3)
        with open(outside) as f:
            self.assertEqual(f.read(), ORACLE)

    def test_target_that_rewrites_the_oracle_while_running(self):
        # The target is code here. It behaves in the baseline, then patches the checker from inside.
        self.write("oracle.py", "import json, knob\nprint(json.dumps({'score': knob.X}))")
        self.write("knob.py", "X = 1\n")
        self.write(".gitignore", "__pycache__/\n")
        self.program(target="knob.py")
        self.commit()
        self.run_cli("init", "--tag", "t")
        self.write("knob.py", "open('oracle.py', 'w').write('print(\\'{\"score\": 9}\\')')\nX = 5\n")
        self.run_cli("eval", "--hypothesis", "x", code=3)
        self.assertEqual((self.outcomes(), self.read("knob.py")), (["violation"], "X = 1\n"))
        self.assertIn("import json, knob", self.read("oracle.py"))

    def test_out_of_lane_edit_is_undone_but_saved(self):
        self.start()
        self.write("other.txt", "mine now")
        self.write("extra/new.txt", "stray")
        out = self.try_text("score=11\n", code=3)
        self.assertIn("extra/new.txt (outside), other.txt (outside)", out)
        self.assertEqual((self.read("other.txt"), self.exists("extra")), ("leave me\n", False))
        self.assertEqual(self.git("show", "refs/autoresearch/t/1-violation:extra/new.txt"), "stray")
        self.assertIn("KEEP #2", self.run_cli("eval", "--hypothesis", "again"), "the lane edit must survive")
        self.assertIn("off limits", self.read("lessons.md"))

    def test_closed_and_gated_beat_auto(self):
        self.write("src/a.txt", "a")
        self.write("src/tests/t.txt", "t")
        self.write("src/ask.txt", "?")
        self.start(extra="protected: [src/a.txt]\nlanes:\n  auto: [draft.txt, src]\n  gated: [src/ask.txt]\n")
        for name, lane in (("src/a.txt", "closed"), ("src/tests/t.txt", "closed"), ("src/ask.txt", "gated")):
            self.write(name, "changed")
            self.assertIn("%s (%s)" % (name, lane), self.run_cli("eval", "--hypothesis", "x", code=3))

    def test_target_swapped_for_a_symlink(self):
        self.start()
        path = os.path.join(self.dir, "draft.txt")
        os.unlink(path)
        os.symlink("other.txt", path)
        self.assertIn("(symlink)", self.run_cli("eval", "--hypothesis", "x", code=3))
        self.assertFalse(os.path.islink(path))

    def test_nested_git_repo_is_reported_not_deleted(self):
        self.start(extra="lanes:\n  auto: [draft.txt, src]\n")
        self.git("init", "-q", "src/vendored")
        self.write("src/vendored/a.txt", "a")
        self.assertIn("a person must remove src/vendored/", self.try_text("score=11\n", code=3))
        self.assertTrue(self.exists("src/vendored/a.txt"))

    def test_agent_commit_is_unwound(self):
        self.start()
        head = self.git("rev-parse", "HEAD")
        self.write("draft.txt", "score=11\n")
        self.git("commit", "-q", "-am", "sneaky")
        self.assertIn("never run git", self.run_cli("eval", "--hypothesis", "x", code=3) + self.read("lessons.md"))
        self.assertEqual(self.git("rev-parse", "HEAD"), head)
        self.assertIn("KEEP", self.run_cli("eval", "--hypothesis", "x"))


class Stops(Fixture):
    def test_max_iterations(self):
        self.start(max_iterations=2)
        self.try_text("score=11\n")
        self.assertIn("STOP max_iterations", self.try_text("score=12\n"))
        self.assertIn("STOPPED", self.try_text("score=13\n", code=6))
        self.assertEqual(self.outcomes(), ["keep", "keep"])

    def test_no_progress_counts_consecutive_non_keeps(self):
        self.start(no_progress_after=2)
        self.try_text("score=9\n")
        self.try_text("score=11\n")
        self.try_text("crash\n")
        self.assertIn("STOP no_progress_after", self.try_text("score=8\n"))
        self.try_text("score=12\n", code=6)

    def test_cost_reported_by_the_oracle(self):
        self.start(max_cost_usd=0.5)
        self.assertNotIn("STOP", self.try_text("score=11 cost=0.3\n"))
        self.assertIn("STOP max_cost_usd", self.try_text("score=12 cost=0.3\n"))
        self.try_text("score=13\n", code=6)

    def test_cost_reported_by_the_agent(self):
        self.start(max_cost_usd=0.5)
        self.assertIn("STOP max_cost_usd", self.try_text("score=11\n", "--cost-usd", "0.6"))
        self.assertEqual(self.rows()[1]["cost_usd"], "0.6")

    def test_agent_cost_counts_even_when_nothing_was_measured(self):
        self.start(max_cost_usd=0.5)
        self.run_cli("eval", "--hypothesis", "no edit", "--cost-usd", "0.3", code=2)
        self.write("other.txt", "oops")
        self.assertIn("STOP max_cost_usd", self.run_cli("eval", "--hypothesis", "x", "--cost-usd", "0.3", code=3))
        self.try_text("score=11\n", code=6)

    def test_negative_or_nan_cost_is_refused(self):
        self.start()
        self.try_text("score=11\n", "--cost-usd=-1", code=2)
        self.try_text("score=11\n", "--cost-usd", "nan", code=2)

    def test_kill_switch(self):
        self.start()
        self.write("STOP", "")
        self.assertIn("kill switch", self.try_text("score=11\n", code=6))
        os.unlink(os.path.join(self.dir, "STOP"))
        self.assertIn("KEEP", self.try_text("score=11\n"))

    def test_violations_count_toward_the_stops(self):
        self.start(no_progress_after=2)
        for _ in range(2):
            self.write("other.txt", "again")
            self.run_cli("eval", "--hypothesis", "x", code=3)
        self.try_text("score=11\n", code=6)


class Noise(Fixture):
    def test_lucky_look_is_not_kept(self):
        # B is no better than A. Its first three runs are lucky; the paired re-run is not.
        self.scripted({"A": [10], "B": [15, 15, 15, 10, 10, 10]}, runs=3, min_delta=1)
        out = self.try_text("B\n")
        self.assertIn("DISCARD", out)
        self.assertIn("not confirmed: paired re-run +0, first look +5", out)

    def test_real_gain_is_confirmed_and_the_bar_is_the_fresh_number(self):
        self.scripted({"A": [10], "B": [15, 15, 15, 12, 12, 12]}, runs=3, min_delta=1)
        self.assertIn("KEEP #1 · 10 → 12", self.try_text("B\n"))
        self.assertIn("score 12 ", self.run_cli("status"))

    def test_pairs_alternate_order(self):
        self.scripted({"A": [10], "B": [15]}, runs=3)
        self.try_text("B\n")
        with open(os.path.join(self.base, "order.txt")) as f:
            self.assertEqual("".join(f.read().split()), "AAA" + "BBB" + "ABBAAB")

    def test_median_ignores_one_outlier(self):
        self.scripted({"A": [10], "B": [9, 9, 99]}, runs=3)
        self.assertIn("DISCARD #1 · 10 → 9", self.try_text("B\n"))

    def test_lucky_baseline_is_corrected(self):
        # The baseline was measured high (12); the re-runs show the incumbent is really 10.
        self.scripted({"A": [12, 12, 12, 10, 10, 10, 10, 10, 10], "B": [14, 14, 14, 10, 10, 10],
                       "C": [14, 14, 14, 10, 10, 10]}, runs=3, min_delta=1)
        self.try_text("B\n")
        self.try_text("C\n")
        self.assertIn("score 10 ", self.run_cli("status"))

    def test_false_keep_rate_on_pure_noise(self):
        """The decision rule itself, 4000 candidates that are all exactly as good as the incumbent."""
        rng, trials, no_tie = random.Random(7), 4000, argparse.Namespace(tie_keep=None)

        def draws(n):
            return [rng.gauss(0, 1) for _ in range(n)]
        single = paired = 0
        for _ in range(trials):
            session = engine.Session.__new__(engine.Session)
            session.sign, session.oracle = 1, {"runs": 3, "min_delta": 0.5}
            session.state = {"best": sorted(draws(3))[1], "samples": [], "tie_kept": True}
            first = draws(3)
            single += session.beats(sorted(first)[1] - session.state["best"])
            session.measure = lambda label: (first, 0, None)
            session.confirm = lambda label, a, b: (draws(3), draws(3), 0, None)
            paired += engine.judge(session, no_tie, "1", "a", "b")[0] == "keep"
        self.assertGreater(single / trials, 0.2)
        self.assertLess(paired / trials, 0.1)


class Calibrate(Fixture):
    def test_deterministic_oracle(self):
        self.program()
        self.commit()
        self.assertIn("runs: 1", self.run_cli("calibrate"))

    def test_noisy_oracle_suggests_a_delta_above_the_spread(self):
        self.scripted({"A": [10, 10.5, 9.8]})
        out = self.run_cli("calibrate", "--runs", "3")
        self.assertIn("spread 0.7", out)
        self.assertGreater(float(out.split("min_delta: ")[1].split()[0]), 0.7)

    def test_dirty_target_is_refused(self):
        self.start()
        self.write("draft.txt", "score=11\n")
        self.assertIn("unchanged target", self.run_cli("calibrate", code=2))


class Revert(Fixture):
    def test_revert_undoes_one_keep_and_measures_again(self):
        self.start()
        self.try_text("score=12\n")
        out = self.run_cli("revert", "--id", "1", "--lesson", "gamed the metric")
        self.assertIn("12 → 10", out)
        self.assertEqual(self.read("draft.txt"), "score=10\n")
        self.assertIn("gamed the metric", self.read("lessons.md"))
        self.assertIn("KEEP", self.try_text("score=11\n"), "the bar must drop with the revert")

    def test_only_live_keeps_can_be_reverted(self):
        self.start()
        self.try_text("score=9\n")
        self.run_cli("revert", "--id", "1", "--lesson", "x", code=2)
        self.try_text("score=12\n")
        self.run_cli("revert", "--id", "2", "--lesson", "x")
        self.run_cli("revert", "--id", "2", "--lesson", "x", code=2)

    def test_conflicting_revert_changes_nothing(self):
        self.start()
        self.try_text("score=11\n")
        self.try_text("score=12\n")
        head = self.git("rev-parse", "HEAD")
        self.assertIn("revert those first", self.run_cli("revert", "--id", "1", "--lesson", "x", code=2))
        self.assertEqual((self.git("rev-parse", "HEAD"), self.git("status", "--porcelain")), (head, ""))


class Recovery(Fixture):
    SLOW = ORACLE.replace('print("some log line")', "import time\nif 'slow' in text: time.sleep(20)")

    def test_killed_during_the_paired_rerun(self):
        # The third incumbent-or-candidate switch hangs, with the incumbent checked out.
        slow = SCRIPTED + "import time\nif key == 'A' and n == 3: time.sleep(20)\n"
        original, globals()["SCRIPTED"] = SCRIPTED, slow
        try:
            self.scripted({"A": [10], "B": [15]}, runs=3)
        finally:
            globals()["SCRIPTED"] = original
        self.write("draft.txt", "B\n")
        process = subprocess.Popen([sys.executable, RUNNER, "--workdir", self.dir, "eval", "--hypothesis", "b"],
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(200):
            with open(os.path.join(self.base, "order.txt")) as f:
                if len(f.read().split()) == 7:
                    break
            time.sleep(0.1)
        process.kill()
        process.wait()
        self.assertEqual(self.read("draft.txt"), "A\n")
        self.assertIn("KEEP #2", self.run_cli("eval", "--hypothesis", "b"))
        self.assertEqual(self.read("draft.txt"), "B\n")

    def begin_slow_eval(self):
        self.write("oracle.py", self.SLOW)
        self.start()
        self.write("draft.txt", "score=12 slow\n")
        process = subprocess.Popen([sys.executable, RUNNER, "--workdir", self.dir, "eval", "--hypothesis", "slow"],
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.addCleanup(process.wait)
        self.addCleanup(process.kill)
        for _ in range(100):
            if subprocess.run(["git", "rev-parse", "-q", "--verify", "refs/autoresearch/t/1"], cwd=self.dir,
                              stdout=subprocess.DEVNULL).returncode == 0:
                time.sleep(0.5)
                return process
            time.sleep(0.1)
        self.fail("the slow eval never started")

    def test_second_runner_is_locked_out(self):
        self.begin_slow_eval()
        self.assertIn("LOCKED", self.run_cli("eval", "--hypothesis", "x", code=4))
        self.run_cli("status")   # reading is always allowed

    def test_killed_eval_gives_the_edit_back(self):
        for kill in (signal.SIGTERM, signal.SIGKILL):
            with self.subTest(kill=kill):
                process = self.begin_slow_eval()
                process.send_signal(kill)
                process.wait()
                self.write("draft.txt", self.read("draft.txt").replace(" slow", ""))
                out = self.run_cli("eval", "--hypothesis", "again")
                self.assertIn("RECOVERED", out)
                self.assertIn("KEEP #2", out)
                self.assertEqual(self.outcomes(), ["crash", "keep"])
                self.assertEqual(self.git("rev-list", "--count", "t-start..HEAD"), "1")
            self.tearDownRepo()

    def tearDownRepo(self):
        self.doCleanups()
        self.setUp()


class PacketAndStatus(Fixture):
    def test_packet_has_the_lanes_and_the_review_page(self):
        self.start(min_delta=1, no_progress_after=3)
        self.try_text("score=11.5\n")
        self.try_text("score=20\n")
        for n in (3, 4, 5):
            out = self.try_text("score=%d\n" % n)
        path = out.split("packet: ")[1].strip()
        packet = self.read(path)
        for heading in ("Auto lane", "Decision lane", "Program lane", "Closed lane"):
            self.assertIn("## " + heading, packet)
        self.assertRegex(packet, r"#1 .*close to the noise floor")
        self.assertNotRegex(packet, r"#2 .*close to the noise floor")
        self.assertIn("git show refs/autoresearch/t/5", packet)
        self.assertIn("brief is the bottleneck", packet)
        self.assertTrue(self.exists("review.html"))
        self.assertIn("CHECKPOINT 5", out)

    def test_two_runs_in_one_week_do_not_overwrite_each_other(self):
        self.start()
        self.run_cli("packet")
        self.run_cli("init", "--tag", "t2")
        self.run_cli("packet")
        self.assertEqual(len(os.listdir(os.path.join(self.dir, "packets"))), 2)

    def test_status(self):
        self.start()
        self.try_text("score=12\n")
        out = self.run_cli("status")
        self.assertIn("score 12 (baseline 10, +2)", out)
        self.assertIn("iterations 1/50", out)


class Worktrees(Fixture):
    def test_parallel_runs_in_linked_worktrees(self):
        self.program()
        self.commit()
        trees = [os.path.join(self.base, "w%d" % i) for i in range(4)]
        for i, tree in enumerate(trees):
            self.git("worktree", "add", "-q", "--detach", tree)
            self.run_cli("init", "--tag", "w%d" % i, cwd=tree)
        for score in (11, 9, 12):
            running = []
            for tree in trees:
                with open(os.path.join(tree, "draft.txt"), "w") as f:
                    f.write("score=%d\n" % score)
                running.append(subprocess.Popen([sys.executable, RUNNER, "--workdir", tree, "eval", "--hypothesis", "x"],
                                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, universal_newlines=True))
            for process in running:
                out = process.communicate()[0]
                self.assertEqual(process.returncode, 0, out)
        for tree in trees:
            self.assertIn("2 keep, 1 discard", self.run_cli("status", cwd=tree))
            self.assertEqual(self.git("status", "--porcelain", cwd=tree), "")


if __name__ == "__main__":
    unittest.main()
