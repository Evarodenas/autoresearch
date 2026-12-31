#!/usr/bin/env python3
"""
autoresearch_step.py - one headless experiment: propose, claim, edit, eval.

    python3 autoresearch_step.py --workdir <repo> [--model sonnet] [--step-budget-usd 0.5]

The model never measures itself. It is called twice, both times without a shell:

    propose  (read-only tools)  -> ranked hypotheses
    claim    (this script)      -> the first one nobody has tried, taken under a lock
    edit     (edit tools)       -> the one change, inside lanes.auto, behind the guard hook
    eval     (this script)      -> the runner keeps or resets; the model's real cost goes
                                   to --cost-usd, so max_cost_usd covers it

Run it once per iteration from cron or a loop. orchestrate.py runs many at once against
one shared board. Needs an initialised run (`autoresearch_runner.py init`) in --workdir.

Exit codes are the runner's: 0 normal, 2 refused, 3 violation, 4 locked, 6 stopped.
The last stdout line is a JSON summary.
"""

import argparse
import contextlib
import csv
import fcntl
import importlib.util
import json
import os
import re
import shlex
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
RUNNER = HERE / "autoresearch_runner.py"
GUARD = HERE.parent / "hooks" / "loop-guard.sh"

OK, REFUSED, VIOLATION, LOCKED, STOPPED = 0, 2, 3, 4, 6

# Outcomes that settle a hypothesis. Anything else (the agent died, made no edit, broke a
# lane) says nothing about the idea, so somebody else may still try it.
SETTLED = {"keep", "discard", "crash"}


def load_runner(path=RUNNER):
    spec = importlib.util.spec_from_file_location("autoresearch_runner", path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


# ---------------------------------------------------------------------------
# The shared board
# ---------------------------------------------------------------------------

STOPWORDS = set(
    "a an the to of in on for and or by with from into so that this it its is be as at "
    "will should would which than then make makes making improve improves better score".split()
)
# Words that turn a hypothesis into a different one however similar the rest is.
POLARITY = set(
    "increase decrease raise lower add remove more less fewer shorter longer higher larger "
    "smaller enable disable before after split merge up down max min faster slower first last "
    "without not no".split()
)


def fingerprint(text):
    words = re.findall(r"\d+(?:\.\d+)?|[^\W\d_]+", text.lower())
    numbers = tuple(w for w in words if w[0].isdigit())  # in order: 1 to 2 is not 2 to 1
    polarity = frozenset(w for w in words if w in POLARITY)
    return numbers, polarity, frozenset(w for w in words if w not in STOPWORDS)


def same_idea(a, b, threshold=0.7):
    """Two hypotheses match when their words overlap and neither a number nor a direction
    differs: 'dropout 0.1' and 'dropout 0.2' are two experiments."""
    (na, pa, wa), (nb, pb, wb) = fingerprint(a), fingerprint(b)
    if na != nb or pa != pb or not (wa | wb):
        return False
    return len(wa & wb) / len(wa | wb) >= threshold


class Board:
    """An append-only event log plus a lessons file, shared by every agent of a run.

    A slot is one step: `begin` reserves an iteration and a budget, `claim` attaches the
    hypothesis, `end` releases the reservation and records the outcome and real cost.
    Caps are checked and reserved under one lock, so N agents cannot jointly overshoot."""

    def __init__(self, root, lease_s=7200):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.log = self.root / "board.jsonl"
        self.lessons_file = self.root / "lessons.md"
        self.lease_s = lease_s

    @contextlib.contextmanager
    def lock(self, name="board"):
        with open(self.root / f"{name}.lock", "w") as handle:
            fcntl.flock(handle, fcntl.LOCK_EX)
            yield

    def events(self):
        if not self.log.exists():
            return []
        events = []
        for line in self.log.read_text(encoding="utf-8").splitlines():
            with contextlib.suppress(json.JSONDecodeError):  # a torn line from a killed writer
                events.append(json.loads(line))
        return events

    def _append(self, kind, **fields):
        with open(self.log, "ab+") as f:
            if f.tell():
                f.seek(-1, os.SEEK_END)
                if f.read(1) != b"\n":
                    f.write(b"\n")
            record = {"event": kind, "at": round(time.time(), 3), **fields}
            f.write((json.dumps(record, ensure_ascii=False) + "\n").encode())

    def add(self, kind, **fields):
        with self.lock():
            self._append(kind, **fields)

    def slots(self, events=None):
        slots = {}
        for e in self.events() if events is None else events:
            if e["event"] == "begin":
                slots[e["slot"]] = {**e, "outcome": None}
            elif e["event"] in ("claim", "end") and e["slot"] in slots:
                began = slots[e["slot"]]["at"]
                slots[e["slot"]].update(e, at=began)
        return slots

    def spent(self, events=None):
        """Dollars gone or promised. A slot that never ended keeps its whole reservation."""
        events = self.events() if events is None else events
        slots = self.slots(events).values()
        return sum(s["cost_usd"] if s["outcome"] else s["reserve_usd"] for s in slots) + sum(
            e["cost_usd"] for e in events if e["event"] == "spend"
        )

    def begin(self, agent, reserve_usd, stops, hold_usd=0.0):
        """Reserve an iteration. Returns (slot, None) or (None, reason to stop)."""
        with self.lock():
            events = self.events()
            slots = self.slots(events)
            if (self.root / "STOP").exists():
                return None, "STOP file"
            if len(slots) >= stops["max_iterations"]:
                return None, f"max_iterations ({stops['max_iterations']})"
            if self.spent(events) + reserve_usd + hold_usd > stops["max_cost_usd"] + 1e-9:
                return None, f"max_cost_usd ({stops['max_cost_usd']}): no room for another step"
            slot = len(slots) + 1
            self._append("begin", slot=slot, agent=agent, reserve_usd=reserve_usd)
            return slot, None

    def claim(self, slot, hypotheses):
        """Atomically take the first hypothesis that nobody holds or has settled, preferring one
        whose lines no other agent is changing: two edits to one passage are usually one idea in
        other words, and only one of them survives the merge. If every idea overlaps, the one that
        overlaps least wins. An idea that twice ended without a measurement is dropped too.

        `hypotheses` are strings, or dicts from `located`. Returns the hypothesis text or None."""
        with self.lock():
            now, events = time.time(), self.events()
            lost = self.lost(events)
            settled, unsettled = [], []
            for s in self.slots(events).values():
                if not s.get("hypothesis"):
                    continue
                running = not s["outcome"] and now - s["at"] < self.lease_s
                if running or (s["outcome"] in SETTLED and s.get("head") not in lost):
                    settled.append(s["hypothesis"])
                else:
                    unsettled.append(s["hypothesis"])
            occupied = self.occupied(slot, events)
            free = []
            for idea in hypotheses:
                idea = {"hypothesis": idea, "lines": []} if isinstance(idea, str) else idea
                hypothesis, lines = idea["hypothesis"], idea["lines"]
                failures = sum(same_idea(hypothesis, other) for other in unsettled)
                if failures < 2 and not any(same_idea(hypothesis, other) for other in settled):
                    free.append((len(occupied.intersection(lines)) / max(len(lines), 1), idea))
            if not free:
                return None
            _, best = min(free, key=lambda pair: pair[0])  # the first of equals: ideas are ranked
            self._append("claim", slot=slot, hypothesis=best["hypothesis"], lines=best["lines"])
            return best["hypothesis"]

    def occupied(self, slot, events):
        """Lines that other agents are changing, or have changed and not merged yet."""
        merged = max((e["at"] for e in events if e["event"] == "tournament"), default=0)
        slots = self.slots(events)
        return {line for s in slots.values() if s["agent"] != slots[slot]["agent"]
                and s["at"] > merged and s["outcome"] in (None, "keep") for line in s.get("lines", [])}

    @staticmethod
    def lost(events):
        """Kept commits that a tournament could not merge: proven once, absent from the champion."""
        return {sha for e in events if e["event"] == "tournament" for sha in e["conflicts"]}

    def lessons(self):
        return self.lessons_file.read_text(encoding="utf-8") if self.lessons_file.exists() else ""

    def share_lessons(self, text):
        with self.lock():
            known = set(self.lessons().splitlines())
            fresh = [ln for ln in text.splitlines() if ln.strip() and ln not in known]
            if fresh:
                with open(self.lessons_file, "a", encoding="utf-8") as f:
                    f.write("\n".join(fresh) + "\n")

    def digest(self, limit=60):
        """What the next agent needs to know, newest last."""
        lines, events = [], self.events()
        lost = self.lost(events)
        for s in self.slots(events).values():
            if not s.get("hypothesis"):
                continue
            if s.get("head") in lost and s["outcome"] == "keep":
                lines.append(f"- worked on another branch but did not merge, redo it if the files still lack it: {s['hypothesis']}")
            elif s["outcome"] in SETTLED:
                delta = s.get("delta")
                lines.append(f"- {s['outcome']}{f' ({delta})' if delta else ''}: {s['hypothesis']}")
            elif not s["outcome"]:
                lines.append(f"- running now ({s['agent']}): {s['hypothesis']}")
        return "\n".join(lines[-limit:]) or "- nothing yet"


# ---------------------------------------------------------------------------
# The agent
# ---------------------------------------------------------------------------

ROLES = {
    "refine": "Push further along whatever has been kept so far. Prefer the smallest change with "
    "a clear mechanism.",
    "explore": "Other agents are refining the current best. Look where they are not looking: "
    "propose changes that differ in kind, not in degree, from everything listed as tried.",
}

PROPOSE = """You are one researcher in an autonomous optimisation loop. Goal: {goal}

# Brief, written by the human
{brief}

# Files you may change: {auto}
Metric: {metric} ({direction}). {reads_as}

# Tried or in progress, across all agents
{digest}

# Lessons, all binding
{lessons}

# Your role
{role}

Read the files, then propose {n} hypotheses, best first. Each is ONE conceptual change, specific
enough to be proved wrong. `change` names it in at most 15 words. `why` says how it moves the metric
and what result would prove it wrong. `file`, `first_line` and `last_line` are the lines it would
change, as they are now. Other agents are answering this same question right now, so spread out: no
two of your hypotheses may change the same passage. Never repeat or reword anything listed as tried
or in progress. Do not edit anything yet."""

EDIT = """Implement exactly this hypothesis and nothing else:

{hypothesis}
{why}

Edit only: {auto}. Make the change real: never special-case the metric. Do not measure or commit;
the harness does both when you finish. Reply with one sentence on what you changed."""

SCHEMA = {
    "type": "object",
    "properties": {"hypotheses": {"type": "array", "minItems": 1, "items": {
        "type": "object",
        "properties": {
            "change": {"type": "string"}, "why": {"type": "string"}, "file": {"type": "string"},
            "first_line": {"type": "integer"}, "last_line": {"type": "integer"}},
        "required": ["change", "why", "file", "first_line", "last_line"],
    }}},
    "required": ["hypotheses"],
}


class AgentError(Exception):
    def __init__(self, message, cost=0.0):
        super().__init__(message)
        self.cost = cost


def run_agent_process(cmd, prompt, workdir, timeout, env=None):
    try:
        proc = subprocess.run(
            cmd, input=prompt, cwd=workdir, capture_output=True, text=True, timeout=timeout,
            env={**os.environ, "AUTORESEARCH_WORKDIR": str(workdir), **(env or {})},
        )
    except subprocess.TimeoutExpired:
        raise AgentError(f"agent exceeded {timeout}s", cost=None)
    except OSError as e:
        raise AgentError(f"cannot start agent: {e}")
    try:
        reply = json.loads(proc.stdout.strip().splitlines()[-1])
    except (IndexError, json.JSONDecodeError):
        raise AgentError(f"agent exit {proc.returncode}: {(proc.stderr or proc.stdout)[-300:]}", cost=None)
    return proc.returncode, reply


class ClaudeAgent:
    """Claude Code without a shell, MCP servers or project settings, behind the guard hook."""

    def __init__(self, workdir, model, timeout, budget):
        self.workdir, self.model, self.timeout, self.budget = workdir, model, timeout, budget
        self.session = None

    def _call(self, prompt, tools, extra, budget):
        hook = {"type": "command", "command": f"bash {shlex.quote(str(GUARD))}", "timeout": 20,
                "onFailure": "block"}  # a guard that cannot run refuses the call
        settings = {"hooks": {"PreToolUse": [{"matcher": "*", "hooks": [hook]}]}}
        cmd = ["claude", "-p", "--output-format", "json", "--tools", tools,
               "--permission-mode", "acceptEdits", "--setting-sources", "user",
               "--strict-mcp-config", "--disable-slash-commands",
               "--settings", json.dumps(settings), "--max-budget-usd", f"{budget:.4f}", *extra]
        if self.model:
            cmd += ["--model", self.model]
        code, reply = run_agent_process(cmd, prompt, self.workdir, self.timeout)
        cost = float(reply.get("total_cost_usd") or 0)
        if code or reply.get("is_error"):
            raise AgentError(str(reply.get("result") or reply.get("subtype"))[:300], cost)
        self.session = reply["session_id"]
        return reply, cost

    def propose(self, prompt):
        reply, cost = self._call(prompt, "Read,Grep,Glob",
                                 ["--json-schema", json.dumps(SCHEMA)], self.budget)
        return (reply.get("structured_output") or {}).get("hypotheses") or [], cost

    def edit(self, prompt, budget):
        reply, cost = self._call(prompt, "Read,Edit,Write,Grep,Glob",
                                 ["--resume", self.session], budget)
        return str(reply.get("result", "")).strip(), cost


class CommandAgent:
    """Any other runtime: a command that reads the prompt on stdin, runs in the workdir with
    AUTORESEARCH_PHASE=propose|edit, and prints one JSON line:
    {"hypotheses": [...]} or {"notes": "..."}, plus "cost_usd". A hypothesis is a string, or an
    object as in SCHEMA, which also keeps agents off each other's lines."""

    def __init__(self, command, workdir, timeout):
        self.command, self.workdir, self.timeout = shlex.split(command), workdir, timeout

    def _call(self, phase, prompt):
        code, reply = run_agent_process(self.command, prompt, self.workdir, self.timeout,
                                        {"AUTORESEARCH_PHASE": phase})
        cost = float(reply.get("cost_usd") or 0)
        if code:
            raise AgentError(f"agent exit {code} in {phase}", cost)
        return reply, cost

    def propose(self, prompt):
        reply, cost = self._call("propose", prompt)
        return reply.get("hypotheses") or [], cost

    def edit(self, prompt, budget):
        reply, cost = self._call("edit", prompt)
        return str(reply.get("notes", "")), cost


# ---------------------------------------------------------------------------
# The step
# ---------------------------------------------------------------------------

def git(workdir, *args):
    return subprocess.run(["git", *args], cwd=workdir, check=True, capture_output=True,
                          text=True).stdout.strip()


def results(workdir):
    path = Path(workdir) / "results.tsv"
    if not path.exists():
        return []
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f, delimiter="\t"))


def located(idea, workdir):
    """A proposal with its line numbers turned into the text of those lines, because the numbers
    stop matching between agents after the first keep. One line of margin on each side: git
    cannot merge edits to neighbouring lines."""
    if isinstance(idea, str):
        return {"hypothesis": idea, "why": "", "lines": []}
    lines = []
    with contextlib.suppress(KeyError, OSError, TypeError, ValueError):
        file = Path(workdir, idea["file"]).resolve().relative_to(Path(workdir).resolve())
        text = Path(workdir, file).read_text(encoding="utf-8").splitlines()
        span = text[max(idea["first_line"] - 2, 0):idea["last_line"] + 1]
        # skip lines such as "}" that say nothing about where they are
        lines = [f"{file}: {ln.strip()}" for ln in span if len(re.findall(r"\w", ln)) > 3]
    return {"hypothesis": " ".join(idea["change"].split()), "why": idea.get("why", ""), "lines": lines}


def program_body(path):
    text = Path(path).read_text(encoding="utf-8")
    match = re.match(r"---\s*\n.*?\n---\s*\n", text, re.S)
    return text[match.end():].strip() if match else text.strip()


def run_step(workdir, program, board, agent, name="solo", role="refine", reserve_usd=0.5,
             hold_usd=0.0, exclusive=False, runner_path=RUNNER):
    """One iteration. Returns (exit code, summary dict)."""
    runner = load_runner(runner_path)
    try:
        contract, _ = runner.load_contract(str(program), str(workdir))
    except runner.Exit as e:
        return REFUSED, {"error": str(e)}
    if git(workdir, "status", "--porcelain"):
        return REFUSED, {"error": f"{workdir} has uncommitted changes; a step starts from a clean tree"}

    drop_interrupted(workdir, contract)

    slot, stop = board.begin(name, reserve_usd, contract["stops"], hold_usd)
    if stop:
        return STOPPED, {"stop": stop}

    end = {"outcome": "error", "cost_usd": 0.0}
    code = OK
    try:
        oracle, auto = contract["oracle"], ", ".join(contract["lanes"]["auto"])
        prompt = PROPOSE.format(
            goal=contract["goal"], brief=program_body(program), auto=auto, metric=oracle["metric"],
            direction="higher is better" if oracle["direction"] == "max" else "lower is better",
            reads_as=oracle.get("reads_as", ""), digest=board.digest(),
            lessons=board.lessons().strip() or "none yet", role=ROLES[role], n=5)
        hypotheses, cost = agent.propose(prompt)
        end["cost_usd"] += cost

        if not hypotheses:
            raise AgentError("the agent proposed nothing")
        ideas = [located(h, workdir) for h in hypotheses]
        hypothesis = board.claim(slot, ideas)
        if not hypothesis:
            end["outcome"] = "duplicate"
            return OK, end
        end["hypothesis"] = hypothesis

        why = next(i["why"] for i in ideas if i["hypothesis"] == hypothesis)

        left = reserve_usd - end["cost_usd"]
        if left <= 0:
            raise AgentError("step budget spent before the edit")
        notes, cost = agent.edit(EDIT.format(hypothesis=hypothesis, why=why, auto=auto), left)
        end["cost_usd"] += cost

        code = evaluate(workdir, board, contract, hypothesis, notes, end, exclusive, runner_path)
        return code, end
    except AgentError as e:
        # cost None: it died without a bill, so charge the reservation rather than guess low
        end["cost_usd"] = reserve_usd if e.cost is None else end["cost_usd"] + e.cost
        end["error"] = str(e)
        return OK, end
    finally:
        git(workdir, "reset", "-q", "--hard")
        git(workdir, "clean", "-fdq")
        board.add("end", slot=slot, **end)


def drop_interrupted(workdir, contract):
    """A step killed inside eval leaves its commit on the branch. The runner has it saved under a
    ref and will log it as a crash; step off it, so the next edit is not stacked on top."""
    path = Path(workdir) / "state" / f"{contract['name']}.json"
    state = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    if (state.get("pending") or {}).get("commit"):
        git(workdir, "reset", "-q", "--hard", state["head"])


def evaluate(workdir, board, contract, hypothesis, notes, end, exclusive, runner_path):
    before = len(results(workdir))
    cmd = [sys.executable, str(runner_path), "--workdir", str(workdir), "eval",
           "--hypothesis", hypothesis, "--notes", " ".join(notes.split())[:300],
           "--cost-usd", f"{end['cost_usd']:.6f}"]
    with board.lock("oracle") if exclusive else contextlib.nullcontext():
        for attempt in range(5):
            proc = subprocess.run(cmd, capture_output=True, text=True)
            if proc.returncode != LOCKED:
                break
            time.sleep(2 ** attempt)

    rows = results(workdir)
    if len(rows) > before:
        row = rows[-1]
        end.update(outcome=row["outcome"], delta=row.get("delta"),
                   metric_before=row.get("metric_before"), metric_after=row.get("metric_after"))
        # the runner's row holds our cost plus whatever the oracle itself charged
        with contextlib.suppress(KeyError, TypeError, ValueError):
            end["cost_usd"] = max(end["cost_usd"], float(row["cost_usd"]))
    elif proc.returncode == VIOLATION:
        end["outcome"] = "violation"
    elif proc.returncode == REFUSED:
        end["outcome"] = "no-change"
    if proc.returncode != OK:
        end["error"] = (proc.stderr or proc.stdout).strip()[-400:]
    end["head"] = git(workdir, "rev-parse", "HEAD")

    lessons = Path(workdir) / contract.get("lessons", "lessons.md")
    if lessons.exists():
        board.share_lessons(lessons.read_text(encoding="utf-8"))
    return OK if proc.returncode == REFUSED else proc.returncode


def add_agent_arguments(parser):
    parser.add_argument("--program", default="program.md", help="path to program.md")
    parser.add_argument("--model", help="model for claude -p")
    parser.add_argument("--agent-cmd", help="use another runtime; see CommandAgent for the protocol")
    parser.add_argument("--step-budget-usd", type=float, default=0.5, help="reserved per step")
    parser.add_argument("--agent-timeout", type=int, default=900, help="seconds per agent call")
    parser.add_argument("--exclusive-oracle", action="store_true",
                        help="one oracle at a time: for timing metrics or a single GPU")
    parser.add_argument("--runner", default=str(RUNNER), help=argparse.SUPPRESS)


def main():
    parser = argparse.ArgumentParser(description="Run one headless autoresearch experiment.")
    parser.add_argument("--workdir", default=".")
    parser.add_argument("--board", help="shared board (default: <workdir>/state/board)")
    parser.add_argument("--agent", default="solo", help="this agent's name on the board")
    parser.add_argument("--role", choices=ROLES, default="refine")
    parser.add_argument("--hold-usd", type=float, default=0.0, help=argparse.SUPPRESS)
    add_agent_arguments(parser)
    a = parser.parse_args()

    workdir = Path(a.workdir).resolve()
    agent = (CommandAgent(a.agent_cmd, workdir, a.agent_timeout) if a.agent_cmd
             else ClaudeAgent(workdir, a.model, a.agent_timeout, a.step_budget_usd))
    if not (workdir / "state" / "guard.json").exists():
        print(json.dumps({"error": f"no run in {workdir}: run `autoresearch_runner.py init` first"}))
        sys.exit(REFUSED)
    with open(workdir / "state" / "step.lock", "w") as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print(json.dumps({"error": "another step is running in this workdir"}))
            sys.exit(LOCKED)
        code, summary = run_step(
            workdir, workdir / a.program, Board(a.board or workdir / "state" / "board"), agent, a.agent,
            a.role, a.step_budget_usd, a.hold_usd, a.exclusive_oracle, a.runner)
    print(json.dumps(summary, ensure_ascii=False))
    sys.exit(code)


if __name__ == "__main__":
    main()
