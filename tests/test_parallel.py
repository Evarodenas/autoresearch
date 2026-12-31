#!/usr/bin/env python3
"""
Checks for the parallel layer: board, step, orchestrator, tournament, guard hook.

    python3 tests/test_parallel.py        # no network, no model: a scripted agent stands in

The oracle and the agent are scripts written into a temporary repo. The target has eight
independent knobs, each with one best setting, so the right answer is known.
"""

import json
import os
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RUNNER = os.environ.get("AUTORESEARCH_RUNNER", str(ROOT / "scripts" / "autoresearch_runner.py"))
sys.path.insert(0, str(ROOT / "scripts"))

from autoresearch_step import Board, located, same_idea  # noqa: E402

STOPS = {"max_iterations": 1000, "max_cost_usd": 1000}

PROGRAM = """---
name: knobs
goal: Raise the score.
target: target.txt
oracle:
  command: "python3 oracle.py {{target}}"
  reads_as: "points, higher is better"
  metric: score
  direction: max
  runs: {runs}
  min_delta: {min_delta}
stops:
  max_iterations: {max_iterations}
  max_cost_usd: {max_cost_usd}
  no_progress_after: {no_progress_after}
frozen: [oracle.py]
lessons: lessons.md
---
Turn the knobs.
"""

# Every knob on its own paragraph, so changes to different knobs merge cleanly.
TARGET = "\n\n\n\n".join(f"knob{i} = 0" for i in range(8)) + "\n"

ORACLE = """
import json, re, sys, time, random
knobs = dict(re.findall(r"(knob\\d) = (\\d+)", open(sys.argv[1]).read()))
time.sleep({delay})
score = sum(int(v) == 3 for v in knobs.values()) + random.uniform(-{noise}, {noise})
print(json.dumps({{"score": score, "cost_usd": {cost}}}))
"""

# Proposes every knob setting in a fixed order, the same for all agents, so only the board
# can keep them apart.
AGENT = """
import json, os, re, sys, time
prompt = sys.stdin.read()
time.sleep({delay})
if os.environ["AUTORESEARCH_PHASE"] == "propose":
    ideas = [f"set knob{{k}} to {{v}}" for v in (1, 2, 3) for k in range(8)]
    print(json.dumps({{"hypotheses": ideas, "cost_usd": 0.01}}))
else:
    knob, value = re.search(r"set (knob\\d) to (\\d)", prompt).groups()
    text = open("target.txt").read()
    open("target.txt", "w").write(re.sub(knob + r" = \\d+", f"{{knob}} = {{value}}", text))
    {extra}
    print(json.dumps({{"notes": "ok", "cost_usd": 0.01}}))
"""


def sh(*args, cwd, **kw):
    return subprocess.run(args, cwd=cwd, capture_output=True, text=True, **kw)


class Repo:
    def __init__(self, tmp, runs=1, min_delta=0.5, noise=0, oracle_delay=0, oracle_cost=0,
                 agent_delay=0, extra="pass", max_iterations=100, max_cost_usd=100,
                 no_progress_after=30):
        self.path = Path(tmp) / "repo"
        self.path.mkdir()
        write = lambda name, text: (self.path / name).write_text(text)  # noqa: E731
        write("program.md", PROGRAM.format(runs=runs, min_delta=min_delta, max_iterations=max_iterations,
                                           max_cost_usd=max_cost_usd, no_progress_after=no_progress_after))
        write("target.txt", TARGET)
        write("oracle.py", ORACLE.format(delay=oracle_delay, noise=noise, cost=oracle_cost))
        self.agent = Path(tmp) / "agent.py"
        self.agent.write_text(AGENT.format(delay=agent_delay, extra=extra))
        self.git("init", "-q")
        self.git("config", "user.name", "t")
        self.git("config", "user.email", "t@example.com")
        self.git("add", "-A")
        self.git("commit", "-qm", "start")
        self.org = Path(tmp) / "repo-t-org"

    def git(self, *args):
        return sh("git", *args, cwd=self.path, check=True).stdout.strip()

    def command(self, *extra, agents=4):
        return [sys.executable, str(ROOT / "scripts" / "orchestrate.py"), "run", "--workdir",
                str(self.path), "--tag", "t", "--agents", str(agents), "--runner", RUNNER,
                "--agent-cmd", f"{sys.executable} {self.agent}", "--step-budget-usd", "0.02", *extra]

    def run(self, *extra, agents=4):
        return sh(*self.command(*extra, agents=agents), cwd=self.path)

    def board(self):
        return Board(self.org / "board")

    def score(self, ref="autoresearch/t"):
        return self.git("show", f"{ref}:target.txt").count("= 3")

    def events(self, kind):
        return [e for e in self.board().events() if e["event"] == kind]


class TempCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = os.path.realpath(tmp.name)


class TestBoard(TempCase):
    def test_same_idea(self):
        for a, b, expected in [
            ("Shorten the opening hook to 25 words", "shorten opening hook to 25 words.", True),
            ("Set dropout to 0.1", "Set dropout to 0.2", False),
            ("Move knob 1 to 2", "Move knob 2 to 1", False),
            ("Increase the learning rate warmup", "Decrease the learning rate warmup", False),
            ("Cache the parsed config", "Vectorise the inner loop", False),
        ]:
            self.assertEqual(same_idea(a, b), expected, (a, b))

    def test_racing_agents_never_share_a_claim(self):
        ideas = [f"set knob {i}" for i in range(20)]

        def agent(n):
            board = Board(self.tmp)
            slot, _ = board.begin(f"a{n}", 0, STOPS)
            return board.claim(slot, ideas)

        with ThreadPoolExecutor(20) as pool:
            claims = list(pool.map(agent, range(20)))
        self.assertEqual(sorted(claims), sorted(ideas))

    def test_racing_agents_never_overshoot_the_caps(self):
        def agent(n):
            return Board(self.tmp).begin(f"a{n}", 0.5, {"max_iterations": 100, "max_cost_usd": 3})[0]

        with ThreadPoolExecutor(20) as pool:
            slots = [s for s in pool.map(agent, range(20)) if s]
        self.assertEqual(len(slots), 6)

    def test_only_a_measured_result_retires_an_idea(self):
        board = Board(self.tmp)
        for idea, outcomes, free in [("alpha", ["abandoned"], True), ("beta", ["no-change"], True),
                                     ("gamma", ["no-change", "abandoned"], False), ("delta", ["crash"], False),
                                     ("omega", ["discard"], False)]:
            for outcome in outcomes:
                slot, _ = board.begin("a1", 0, STOPS)
                self.assertEqual(board.claim(slot, [idea]), idea)
                board.add("end", slot=slot, outcome=outcome, cost_usd=0)
            self.assertEqual(board.claim(board.begin("a2", 0, STOPS)[0], [idea]) == idea, free, idea)

    def test_a_kept_idea_that_failed_to_merge_can_be_redone(self):
        board = Board(self.tmp)
        slot, _ = board.begin("a1", 0, STOPS)
        board.claim(slot, ["try it"])
        board.add("end", slot=slot, outcome="keep", cost_usd=0, head="abc")
        self.assertIsNone(board.claim(board.begin("a2", 0, STOPS)[0], ["try it"]))
        board.add("tournament", conflicts=["abc"])
        self.assertIn("still lack it: try it", board.digest())
        self.assertEqual(board.claim(board.begin("a3", 0, STOPS)[0], ["try it"]), "try it")

    def test_agents_are_kept_off_each_others_lines(self):
        board = Board(self.tmp)
        begin = lambda agent: board.begin(agent, 0, STOPS)[0]  # noqa: E731
        idea = lambda text, *lines: {"hypothesis": text, "lines": list(lines)}  # noqa: E731
        opening = idea("Trim the opener", "a", "b")
        # the same thought in words that share nothing, then a worse idea about another passage
        ideas = [idea("Start with a concrete fact", "b", "c"), idea("Vary sentence length", "x", "y")]
        one = begin("a1")
        self.assertEqual(board.claim(one, [opening]), "Trim the opener")
        two = begin("a2")
        self.assertEqual(board.claim(two, ideas), "Vary sentence length")
        # its own lines are free to an agent; when all ideas overlap the least overlap wins
        board.add("end", slot=one, outcome="keep", cost_usd=0, head="1")
        self.assertEqual(board.claim(begin("a1"), [idea("Sharpen it", "a")]), "Sharpen it")
        self.assertEqual(board.claim(begin("a3"), [idea("P", "a", "x"), idea("Q", "b", "q", "r")]), "Q")
        # a merged round frees every line
        board.add("tournament", conflicts=[])
        self.assertEqual(board.claim(begin("a4"), ideas), "Start with a concrete fact")

    def test_line_numbers_become_text(self):
        Path(self.tmp, "f.py").write_text("one = 1\ntwo = 2\n}\nthree = 3\nfour = 4\nfive = 5\n")
        idea = {"change": "c", "why": "w", "file": "f.py", "first_line": 3, "last_line": 4}
        self.assertEqual(located(idea, self.tmp)["lines"], ["f.py: two = 2", "f.py: three = 3", "f.py: four = 4"])
        self.assertEqual(located({**idea, "file": "gone.py"}, self.tmp)["lines"], [])

    def test_a_dead_agents_claim_expires(self):
        board = Board(self.tmp, lease_s=0.05)
        board.claim(board.begin("a1", 0, STOPS)[0], ["try it"])
        self.assertIsNone(board.claim(board.begin("a2", 0, STOPS)[0], ["try it"]))
        time.sleep(0.1)
        self.assertEqual(board.claim(board.begin("a3", 0, STOPS)[0], ["try it"]), "try it")

    def test_survives_a_torn_line(self):
        board = Board(self.tmp)
        board.begin("a1", 0, STOPS)
        with open(board.log, "a") as f:
            f.write('{"event": "begin", "slo')
        self.assertEqual(board.begin("a2", 0, STOPS)[0], 2)
        self.assertEqual(len(board.slots()), 2)


class TestOrchestrator(TempCase):
    def test_four_agents_reach_the_optimum_and_the_checkout_is_untouched(self):
        repo = Repo(self.tmp)
        before = repo.git("rev-parse", "HEAD"), repo.git("branch", "--show-current")
        done = repo.run()
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(repo.score(), 8, done.stdout)
        slots = list(repo.board().slots().values())
        tried = [s["hypothesis"] for s in slots if s.get("hypothesis")]
        self.assertEqual(len(tried), len(set(tried)), "a hypothesis was tried twice")
        self.assertFalse([s for s in slots if s["outcome"] in ("error", "abandoned", None)])
        self.assertTrue([e for e in repo.events("tournament") if e["grafted"]], "nothing was grafted")
        self.assertEqual(before, (repo.git("rev-parse", "HEAD"), repo.git("branch", "--show-current")))
        self.assertEqual(repo.git("status", "--porcelain"), "")
        packet = (repo.org / "packet.md").read_text()
        self.assertIn("score: 0 -> 8", packet)
        self.assertEqual(len((repo.org / "results.tsv").read_text().splitlines()), len(slots) + 1)

    def test_same_first_idea_in_other_words_still_merges_from_every_agent(self):
        # What four real agents did: all led with one passage, reworded, and three were thrown away.
        repo = Repo(self.tmp, max_iterations=4)
        repo.agent.write_text(repo.agent.read_text().replace(
            'ideas = [f"set knob{k} to {v}" for v in (1, 2, 3) for k in range(8)]',
            """words = os.urandom(8).hex()
    where = [(k, k * 4 + 1) for k in range(8)]
    ideas = [dict(change=f"set knob{k} to 3", why=words, file="target.txt", first_line=n, last_line=n)
             for k, n in where]
    ideas[0]["change"] = f"{words} set knob0 to 3" """))
        done = repo.run()
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(repo.score(), 4, done.stdout)

    def test_iteration_cap_covers_the_whole_org(self):
        repo = Repo(self.tmp, max_iterations=6)
        self.assertIn("max_iterations", repo.run().stdout)
        self.assertEqual(len(repo.board().slots()), 6)

    def test_cost_cap_covers_agents_oracle_and_tournament(self):
        repo = Repo(self.tmp, max_cost_usd=1, oracle_cost=0.02)
        self.assertIn("max_cost_usd", repo.run().stdout)
        spent = repo.board().spent()
        self.assertLessEqual(spent, 1)
        self.assertGreater(spent, 0.5)

    def test_noise_alone_never_moves_the_champion(self):
        # knobs are set to a value that scores nothing, so every keep is luck
        repo = Repo(self.tmp, noise=1.0, runs=3, min_delta=1.2, max_iterations=24,
                    extra="open('target.txt', 'w').write(re.sub(knob + r' = \\\\d+', knob + ' = 1', text))"
                    .replace("\\\\", "\\"))
        done = repo.run()
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(repo.git("rev-parse", "autoresearch/t"), repo.git("rev-parse", "HEAD"))

    def test_lane_violation_is_refused_and_the_lesson_is_shared(self):
        repo = Repo(self.tmp, max_iterations=4, extra="open('oracle.py', 'a').write('#')")
        done = repo.run()
        outcomes = {s["outcome"] for s in repo.board().slots().values()}
        self.assertEqual(outcomes, {"violation"}, done.stdout + done.stderr)
        self.assertIn("oracle.py", repo.board().lessons())
        self.assertEqual(repo.git("rev-parse", "autoresearch/t"), repo.git("rev-parse", "HEAD"))

    def test_interrupt_then_resume_keeps_what_was_found(self):
        repo = Repo(self.tmp, agent_delay=0.15)
        proc = subprocess.Popen(repo.command(), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        deadline = time.time() + 60
        while time.time() < deadline and proc.poll() is None:
            if repo.org.exists() and sum(s["outcome"] == "keep" for s in repo.board().slots().values()) >= 2:
                break
            time.sleep(0.05)
        proc.send_signal(signal.SIGTERM)
        out, _ = proc.communicate(timeout=30)
        self.assertEqual(proc.returncode, 6, out)
        done = repo.run("--resume")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(repo.score(), 8, done.stdout)

    def test_broken_agent_stops_the_run_instead_of_burning_it(self):
        repo = Repo(self.tmp)
        repo.agent.write_text("raise SystemExit('not signed in')")
        done = repo.run()
        self.assertEqual(done.returncode, 2)
        self.assertIn("not signed in", done.stderr)
        self.assertLess(len(repo.board().slots()), 13)

    def test_linked_directories_reach_every_worktree_and_survive(self):
        repo = Repo(self.tmp, max_iterations=3)
        (repo.path / "data").mkdir()
        (repo.path / "data" / "set.csv").write_text("precious")
        oracle = (repo.path / "oracle.py").read_text()
        (repo.path / "oracle.py").write_text("open('data/set.csv').read()\n" + oracle)
        (repo.path / ".gitignore").write_text("data/\n")
        repo.git("add", "-A")
        repo.git("commit", "-qm", "needs data")
        done = repo.run("--link", "data/", agents=2)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual({s["outcome"] for s in repo.board().slots().values()}, {"discard"}, done.stdout)
        self.assertEqual((repo.path / "data" / "set.csv").read_text(), "precious")

    def test_refuses_a_second_run_with_the_same_tag(self):
        repo = Repo(self.tmp, max_iterations=1)
        repo.run()
        self.assertEqual(repo.run().returncode, 2)
        repo.git("branch", "-D", "autoresearch/t")
        self.assertIn("earlier run", repo.run().stderr)

    def test_parallel_beats_one_agent_on_the_clock(self):
        times = {}
        for agents in (1, 4):
            with tempfile.TemporaryDirectory() as tmp:
                repo = Repo(os.path.realpath(tmp), agent_delay=0.4)
                start = time.time()
                repo.run(agents=agents)
                times[agents] = time.time() - start
                self.assertEqual(repo.score(), 8)
                self.assertFalse([s for s in repo.board().slots().values() if "lock" in s.get("error", "")])
        print(f"\n  to the optimum: 1 agent {times[1]:.1f}s, 4 agents {times[4]:.1f}s", file=sys.stderr)
        self.assertLess(times[4], times[1] * 0.6)


class TestStep(TempCase):
    def test_solo_steps_do_not_overlap_and_stop_with_the_run(self):
        repo = Repo(self.tmp, agent_delay=0.3, max_iterations=2)
        sh(sys.executable, RUNNER, "--workdir", str(repo.path), "init", "--program", "program.md",
           "--tag", "solo", cwd=repo.path, check=True)
        cmd = [sys.executable, str(ROOT / "scripts" / "autoresearch_step.py"), "--workdir", str(repo.path),
               "--runner", RUNNER, "--agent-cmd", f"{sys.executable} {repo.agent}"]
        with ThreadPoolExecutor(2) as pool:
            codes = [d.returncode for d in pool.map(lambda _: sh(*cmd, cwd=repo.path), range(2))]
        self.assertEqual(sorted(codes), [0, 4])
        self.assertEqual([sh(*cmd, cwd=repo.path).returncode for _ in range(2)], [0, 6])

    def test_refuses_a_dirty_tree(self):
        repo = Repo(self.tmp)
        step = [sys.executable, str(ROOT / "scripts" / "autoresearch_step.py"), "--runner", RUNNER]
        self.assertIn("no run in", sh(*step, cwd=repo.path).stdout)
        sh(sys.executable, RUNNER, "init", "--program", "program.md", "--tag", "solo", cwd=repo.path, check=True)
        (repo.path / "target.txt").write_text("mine")
        done = sh(*step, cwd=repo.path)
        self.assertEqual(done.returncode, 2, done.stderr)
        self.assertIn("uncommitted", done.stdout)
        self.assertEqual((repo.path / "target.txt").read_text(), "mine")


class TestGuard(TempCase):
    def setUp(self):
        super().setUp()
        root = Path(self.tmp)
        (root / "state").mkdir()
        (root / "src").mkdir()
        (root / "state" / "guard.json").write_text(json.dumps({
            "workdir": self.tmp, "auto": ["draft.md", "src/*"], "gated": ["src/api.py"], "closed": ["README.md"],
            "protected": ["program.md", "tests/*"], "frozen": ["src/eval.py"]}))
        (root / "src" / "link.py").symlink_to(root / "src" / "eval.py")

    def call(self, tool, payload, env=None, cwd=None):
        return sh("bash", str(ROOT / "hooks" / "loop-guard.sh"), cwd=self.tmp, env={**os.environ, **(env or {})},
                  input=payload if isinstance(payload, str) else json.dumps(
                      {"tool_name": tool, "tool_input": payload, "cwd": cwd or self.tmp}))

    def check(self, tool, key, allowed, blocked):
        for value in allowed:
            done = self.call(tool, {key: value})
            self.assertEqual(done.returncode, 0, f"should allow: {value}\n{done.stderr}")
        for value in blocked:
            done = self.call(tool, {key: value})
            self.assertEqual(done.returncode, 2, f"should block: {value}")
            self.assertIn("loop-guard:", done.stderr)

    def test_edits(self):
        self.check("Edit", "file_path",
                   ["draft.md", f"{self.tmp}/draft.md", "src/a.py", "src/new/b.py"],
                   ["README.md", "program.md", "src/eval.py", "src/EVAL.py", "src/api.py", "src/link.py",
                    "src/../program.md", "other/draft.md", "/etc/hosts", "../x", "state/guard.json",
                    ".claude/settings.json", ".git/hooks/pre-commit", "tests/test_a.py", "unlisted.md"])

    def test_shell(self):
        self.check("Bash", "command", [
            "ls -la && cat draft.md | grep foo", "git log --oneline | head -3", "git -C . diff HEAD",
            "python3 src/eval.py draft.md 2>&1 | tail -1", "grep -rn 'rm -rf' src > /dev/null",
            "python3 -c 'print(open(\"draft.md\").read())'", "echo hi > src/a.py",
            "python3 runner.py eval --hypothesis 'remove the git commit step; rm dead code'",
            "sed -n '1,5p' draft.md",
        ], [
            "git commit -am x", "git -C . reset --hard", "/usr/bin/git push", "git -c alias.log='!rm x' log",
            "ls; git checkout .", "ls\ngit stash", "bash -c 'git commit'", "echo $(git commit -m x)",
            'echo "`git clean -fd`"', "X=1 env git add .", "ls | xargs -I {} rm {}", "sudo -u root rm x",
            "rm draft.md", "command rm -rf .", "find . -name '*.py' -delete", "find . -exec rm {} ;",
            "timeout 5 rm x", "if true; then rm x; fi", "(rm x)", "echo x > program.md", "echo x >>src/eval.py",
            "cat a &> results.tsv", "tee src/eval.py < draft.md", "sed -i s/a/b/ src/eval.py",
            "cp a src/eval.py", "mv src/eval.py b", "touch STOP",
            "python3 -c \"open('src/eval.py','w').write('')\"", "python3 - <<'E'\nimport os\nos.remove('x')\nE",
            "node -e \"require('fs').writeFileSync('a','')\"", "echo 'unclosed",
        ])

    def test_fails_closed(self):
        self.assertEqual(self.call("", "not json").returncode, 2)
        self.assertEqual(self.call("Edit", {}).returncode, 2)
        self.assertEqual(self.call("Edit", {"file_path": "draft.md"},
                                   env={"AUTORESEARCH_WORKDIR": "/nowhere"}).returncode, 2)

    def test_silent_outside_a_loop(self):
        with tempfile.TemporaryDirectory() as elsewhere:
            self.assertEqual(self.call("Bash", {"command": "git commit"}, cwd=elsewhere).returncode, 0)


if __name__ == "__main__":
    unittest.main()
