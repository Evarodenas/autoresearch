#!/usr/bin/env python3
"""
orchestrate.py - run N autoresearch agents in parallel on one contract.

    python3 orchestrate.py run --workdir <repo> --program program.md --tag nov02 --agents 4
    python3 orchestrate.py status --workdir <repo> --tag nov02
    python3 orchestrate.py run ... --resume        # after Ctrl-C, STOP or a crash
    python3 orchestrate.py clean --workdir <repo> --tag nov02   # drop worktrees, keep branches

Each round, every agent gets a fresh git worktree at the current champion and its own
runner session. Agents share a board: claimed hypotheses, outcomes and lessons. When the
round is over a tournament re-measures every branch head beside the champion, confirms the
best one on fresh runs, then tries to graft the other agents' kept changes on top. Only
what beats the champion by min_delta when re-measured moves the branch autoresearch/<tag>.

The stops in program.md apply to the whole run, not to each agent: 4 agents spend the same
max_iterations and max_cost_usd as one, sooner. Your checkout is never touched.
"""

import argparse
import csv
import json
import os
import shutil
import signal
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from statistics import median

import autoresearch_step as step
from autoresearch_step import OK, REFUSED, STOPPED, VIOLATION, Board, git

# A background `git gc` in one worktree can take locks that a commit in another needs.
_n = int(os.environ.get("GIT_CONFIG_COUNT") or 0)
os.environ.update({"GIT_CONFIG_COUNT": str(_n + 1), f"GIT_CONFIG_KEY_{_n}": "gc.auto",
                   f"GIT_CONFIG_VALUE_{_n}": "0"})


class Refused(Exception):
    pass


class Org:
    def __init__(self, args):
        self.repo = Path(git(Path(args.workdir).resolve(), "rev-parse", "--show-toplevel"))
        self.tag = args.tag
        self.branch = f"autoresearch/{args.tag}"
        self.root = self.repo.parent / f"{self.repo.name}-{args.tag}-org"

    @property
    def board(self):
        return Board(self.root / "board")

    @property
    def champion(self):
        return git(self.repo, "rev-parse", f"refs/heads/{self.branch}")

    def exists(self):
        return subprocess.run(["git", "rev-parse", "-q", "--verify", f"refs/heads/{self.branch}"],
                              cwd=self.repo, capture_output=True).returncode == 0

    def add_worktree(self, path, sha):
        self.drop_worktree(path)
        git(self.repo, "worktree", "add", "-q", "--detach", str(path), sha)

    def drop_worktree(self, path):
        subprocess.run(["git", "worktree", "remove", "--force", str(path)], cwd=self.repo,
                       capture_output=True)
        shutil.rmtree(path, ignore_errors=True)
        git(self.repo, "worktree", "prune")


# ---------------------------------------------------------------------------
# A round: N agents, N worktrees
# ---------------------------------------------------------------------------

class Round:
    def __init__(self, org, number, args, contract):
        self.org, self.number, self.args, self.contract = org, number, args, contract
        self.names = [f"a{i + 1}" for i in range(args.agents)]
        self.children, self.lock = set(), threading.Lock()
        self.budget = args.per_round * args.agents  # shared, so a slow agent delays nobody
        self.fatal = []

    def worktree(self, name):
        return self.org.root / f"r{self.number}-{name}"

    def tag(self, name):
        return f"{self.org.tag}-r{self.number}-{name}"

    def spawn(self, cmd):
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                start_new_session=True)
        with self.lock:
            self.children.add(proc)
        try:
            out, err = proc.communicate()
        finally:
            with self.lock:
                self.children.discard(proc)
        return proc.returncode, out.strip(), err.strip()

    def kill(self):
        with self.lock:
            for proc in self.children:
                try:
                    os.killpg(proc.pid, signal.SIGTERM)
                except ProcessLookupError:
                    pass

    def init(self, name):
        path = self.worktree(name)
        for shared in self.args.link:
            source, target = (self.org.repo / shared).resolve(), path / shared
            target.parent.mkdir(parents=True, exist_ok=True)
            target.symlink_to(source)
        code, out, err = self.spawn([sys.executable, self.args.runner, "--workdir", str(path), "init",
                                     "--program", self.args.program, "--tag", self.tag(name)])
        if code != OK:
            raise Refused(f"init failed for {name} (exit {code}): {err or out}")
        rows = step.results(path)
        self.org.board.add("spend", what=f"baseline {self.tag(name)}",
                           cost_usd=float((rows[-1].get("cost_usd") if rows else 0) or 0))

    def work(self, name, role):
        """One agent: step until the round's pool is empty or a stop fires."""
        a = self.args
        cmd = [sys.executable, str(step.HERE / "autoresearch_step.py"),
               "--workdir", str(self.worktree(name)), "--program", a.program,
               "--board", str(self.org.board.root), "--agent", name, "--role", role,
               "--step-budget-usd", str(a.step_budget_usd), "--hold-usd", str(self.hold_usd()),
               "--agent-timeout", str(a.agent_timeout), "--runner", a.runner]
        cmd += ["--model", a.model] if a.model else []
        cmd += ["--agent-cmd", a.agent_cmd] if a.agent_cmd else []
        cmd += ["--exclusive-oracle"] if a.exclusive_oracle else []
        errors = 0
        while True:
            with self.lock:
                if self.budget <= 0 or self.fatal:
                    return
                self.budget -= 1
            code, out, err = self.spawn(cmd)
            try:
                end = json.loads(out.splitlines()[-1])
            except (IndexError, json.JSONDecodeError):
                end = {"error": (err or f"step exit {code}")[-400:]}
                self.abandon(name)
            say(f"  {name:<4}{end.get('outcome') or 'stopped':<10}"
                f"{end.get('metric_after') or '':>10}  {end.get('hypothesis') or end.get('error') or end.get('stop')}")
            if code not in (OK, VIOLATION):  # a tampering agent gets STOPPED from its next eval
                return
            errors = errors + 1 if end.get("outcome") == "error" else 0
            if errors == 3:  # a broken login or a bad flag, not bad luck
                self.fatal.append(f"{name}: three agent errors in a row, last: {end['error']}")
                return

    def abandon(self, name):
        for s in self.org.board.slots().values():
            if s["agent"] == name and not s["outcome"]:
                self.org.board.add("end", slot=s["slot"], outcome="abandoned", cost_usd=s["reserve_usd"])

    def hold_usd(self):
        """Money kept back so the tournament can always be paid for."""
        costs = [e["cost_usd"] for e in self.org.board.events()
                 if e["event"] == "spend" and e["what"].startswith("baseline")]
        # each entrant and the champion once, then every entrant confirmed against the champion
        return round(max(costs, default=0) * (3 * len(self.names) + 1), 6)

    def run(self):
        for name in self.names:
            self.org.add_worktree(self.worktree(name), self.org.champion)
        roles = ["refine" if i % 2 == 0 else "explore" for i in range(len(self.names))]
        with ThreadPoolExecutor(len(self.names)) as pool:
            try:
                # the first init alone: it writes the repository-wide info/exclude the others share
                self.init(self.names[0])
                list(pool.map(self.init, self.names[1:]))
                for job in [pool.submit(self.work, n, r) for n, r in zip(self.names, roles)]:
                    job.result()
            except KeyboardInterrupt:
                (self.org.board.root / "STOP").touch()
                self.kill()
                raise
        if self.fatal:
            raise Refused(self.fatal[0])


# ---------------------------------------------------------------------------
# The tournament
# ---------------------------------------------------------------------------

class Arena:
    """Measures any commit with the oracle, in a worktree no agent has touched."""

    def __init__(self, org, contract, runner, link):
        self.org, self.contract, self.runner = org, contract, step.load_runner(runner)
        self.path = org.root / "arena"
        org.add_worktree(self.path, org.champion)
        for shared in link:
            (self.path / shared).parent.mkdir(parents=True, exist_ok=True)
            (self.path / shared).symlink_to((org.repo / shared).resolve())
        self.runs = contract["oracle"]["runs"]
        self.sign = 1 if contract["oracle"]["direction"] == "max" else -1
        self.samples = {}
        self.noisy = False
        self.cost = 0.0

    def checkout(self, sha):
        git(self.path, "reset", "-q", "--hard")
        git(self.path, "checkout", "-q", "--detach", sha)

    def sample(self, sha):
        self.checkout(sha)
        result = self.runner.run_oracle(self.contract, str(self.path))
        self.cost += result["cost"] or 0
        if result["error"] is not None:
            return None
        metric = result["value"]
        seen = self.samples.setdefault(sha, [])
        self.noisy |= bool(seen) and metric != seen[0]
        seen.append(metric)
        return metric

    def compare(self, *shas):
        """Fresh medians, interleaved so drift in the machine or the judge hits all alike.
        With runs: 1 the contract calls the oracle deterministic, so a commit measured twice with
        one answer is not measured again."""
        values = {sha: [] for sha in shas}
        for _ in range(self.runs):
            for sha in values:
                known = self.samples.get(sha, [])
                fixed = self.runs == 1 and not self.noisy and len(known) >= 2
                values[sha].append(known[0] if fixed else self.sample(sha))
        return [None if None in v else median(v) for v in values.values()]

    def gain(self, new, old):
        return (new - old) * self.sign

    def beats(self, challenger, incumbent):
        """The challenger's fresh median if it clears min_delta, else None."""
        old, new = self.compare(incumbent, challenger)
        if old is None or new is None:
            return None
        gain = self.gain(new, old)
        return new if gain > 0 and gain >= self.contract["oracle"]["min_delta"] - 1e-12 else None

    def graft(self, onto, commits):
        """Cherry-pick commits onto a commit. The new sha, or None on conflict."""
        self.checkout(onto)
        done = subprocess.run(["git", "cherry-pick", *commits], cwd=self.path, capture_output=True)
        if done.returncode:
            subprocess.run(["git", "cherry-pick", "--abort"], cwd=self.path, capture_output=True)
            return None
        return git(self.path, "rev-parse", "HEAD")


def heads(org, number, frozen):
    """Every agent branch of a round that kept something: [(agent, sha, commits)]."""
    prefix = f"refs/heads/{org.branch}-r{number}-"
    found = []
    for line in git(org.repo, "for-each-ref", "--format=%(refname) %(objectname)", prefix + "*").splitlines():
        ref, sha = line.split()
        commits = git(org.repo, "rev-list", "--reverse", f"{org.champion}..{sha}").splitlines()
        # the runner already refuses these; a head that got one through must not judge itself
        tampered = frozen and git(org.repo, "diff", "--name-only", org.champion, sha, "--", *frozen)
        if commits and not tampered:
            found.append((ref[len(prefix):], sha, commits))
    return found


def tournament(org, number, contract, args):
    """Decide the next champion on fresh measurements. Returns the board event."""
    champion, entrants = org.champion, heads(org, number, contract["frozen"])
    event = {"round": number, "base": champion, "champion": champion, "metric": None,
             "winner": None, "grafted": [], "conflicts": [], "entrants": []}
    if entrants:
        arena = Arena(org, contract, args.runner, args.link)
        base, *scores = arena.compare(champion, *[sha for _, sha, _ in entrants])
        if base is None:
            raise Refused("the oracle fails on the champion, so nothing can be compared with it")
        event["metric"] = event["base_metric"] = base
        event["entrants"] = [{"agent": a, "sha": sha, "metric": m}
                             for (a, sha, _), m in zip(entrants, scores)]
        ranked = [e for e, m in sorted(((e, m) for e, m in zip(entrants, scores) if m is not None),
                                       key=lambda pair: -arena.gain(pair[1], base))]
        # The best of several noisy scores is flattered by its luck, so it has to win again.
        for name, sha, _ in ranked:
            metric = arena.beats(sha, champion)
            if metric is not None:
                event.update(winner=name, champion=sha, metric=metric)
                break
        for name, sha, commits in ranked if event["winner"] else []:
            if name == event["winner"]:
                continue
            # The branch as a whole first; its commits one by one if that conflicts or adds nothing.
            for bundle in [commits] + ([[c] for c in commits] if len(commits) > 1 else []):
                if org.board.spent() + arena.cost >= contract["stops"]["max_cost_usd"]:
                    break
                candidate = arena.graft(event["champion"], bundle)
                if not candidate:
                    event["conflicts"] += bundle if len(bundle) == 1 else []
                    continue
                metric = arena.beats(candidate, event["champion"])
                if metric is not None:
                    event.update(champion=candidate, metric=metric)
                    event["grafted"].append({"agent": name, "commits": bundle})
                    if bundle == commits:
                        break
        org.board.add("spend", what=f"tournament {number}", cost_usd=round(arena.cost, 6))
        if event["champion"] != champion:
            git(org.repo, "update-ref", f"refs/heads/{org.branch}", event["champion"], champion)
        org.drop_worktree(arena.path)
    org.board.add("tournament", **event)
    return event


# ---------------------------------------------------------------------------
# Commands
# ---------------------------------------------------------------------------

def say(line):
    print(line, flush=True)


def exclude_links(org, links):
    """A .gitignore line like `data/` matches a directory but not the symlink that replaces it,
    and an unignored symlink would count as an edit."""
    path = Path(git(org.repo, "rev-parse", "--path-format=absolute", "--git-path", "info/exclude"))
    path.parent.mkdir(exist_ok=True)
    text = path.read_text(encoding="utf-8") if path.exists() else ""
    missing = [f"/{link.strip('/')}" for link in links if f"/{link.strip('/')}" not in text.splitlines()]
    if missing:
        path.write_text(text.rstrip("\n") + "\n" + "\n".join(missing) + "\n", encoding="utf-8")


def run(args):
    org = Org(args)
    args.runner = str(Path(args.runner).resolve())
    if org.exists() != args.resume:
        raise Refused(f"{org.branch} " + ("does not exist; drop --resume" if args.resume else
                                          "already exists; pass --resume or another --tag"))
    if not args.resume and org.root.exists():
        raise Refused(f"{org.root} is left over from an earlier run; move it away or use another --tag")
    if not (org.repo / args.program).is_file() or not git(org.repo, "ls-files", "--", args.program):
        raise Refused(f"{args.program} must be committed: each worktree reads its own copy")
    if git(org.repo, "status", "--porcelain", "--untracked-files=no"):
        raise Refused("commit your changes first: agents start from HEAD")
    checked = subprocess.run([sys.executable, args.runner, "--workdir", str(org.repo), "check",
                              "--program", args.program], capture_output=True, text=True)
    if checked.returncode:
        raise Refused((checked.stderr or checked.stdout).strip())
    contract, _ = step.load_runner(args.runner).load_contract(args.program, str(org.repo))
    patience = contract["stops"]["no_progress_after"]
    args.per_round = args.per_round or patience

    exclude_links(org, args.link)
    if args.resume:
        (org.board.root / "STOP").unlink(missing_ok=True)
    else:
        git(org.repo, "branch", org.branch, "HEAD")
        org.board.add("org", base=org.champion, agents=args.agents, per_round=args.per_round)
        lessons = org.repo / contract.get("lessons", "lessons.md")
        if lessons.exists():
            org.board.share_lessons(lessons.read_text(encoding="utf-8"))

    events = org.board.events()
    rounds = [e["round"] for e in events if e["event"] == "round"]
    judged = [e["round"] for e in events if e["event"] == "tournament"]
    if rounds and rounds[-1] not in judged:
        for s in org.board.slots().values():
            if not s["outcome"]:
                org.board.add("end", slot=s["slot"], outcome="abandoned", cost_usd=s["reserve_usd"])
        report_tournament(tournament(org, rounds[-1], contract, args))

    number, idle, reason = max(rounds, default=0), 0, None
    try:
        while not reason:
            number += 1
            org.board.add("round", round=number)
            say(f"round {number}: {args.agents} agents from {org.champion[:9]}")
            before = len(org.board.slots())
            this = Round(org, number, args, contract)
            this.run()
            event = tournament(org, number, contract, args)
            report_tournament(event)
            for name in this.names:
                org.drop_worktree(this.worktree(name))
            idle = 0 if event["winner"] else idle + args.per_round
            reason = why_stop(org, contract, args, this, idle, patience, before)
    except KeyboardInterrupt:
        say("interrupted; kept commits are safe on their branches. Continue with --resume.")
        write_report(org, contract, "interrupted")
        return STOPPED
    finally:
        subprocess.run(["git", "worktree", "prune"], cwd=org.repo, capture_output=True)
    say(f"stopped: {reason}")
    say(f"report: {write_report(org, contract, reason)}")
    return OK


def why_stop(org, contract, args, this, idle, patience, before):
    events = org.board.events()
    slots, stops = len(org.board.slots(events)), contract["stops"]
    if (org.board.root / "STOP").exists():
        return "STOP file"
    if slots >= stops["max_iterations"]:
        return f"max_iterations ({stops['max_iterations']})"
    if org.board.spent(events) + args.step_budget_usd + this.hold_usd() > stops["max_cost_usd"]:
        return f"max_cost_usd ({stops['max_cost_usd']})"
    if idle >= patience:
        return f"no_progress_after ({patience}): no new champion"
    if slots == before:
        return "no agent could start a step"
    return None


def report_tournament(event):
    if event["winner"]:
        grafts = "".join(f" + {len(g['commits'])} from {g['agent']}" for g in event["grafted"])
        say(f"  tournament: {event['winner']} wins{grafts}, "
            f"{event['base_metric']:g} -> {event['metric']:g} re-measured")
    else:
        say(f"  tournament: {len(event['entrants'])} entrants, champion stands")


def write_report(org, contract, reason):
    """packet.md for the human, results.tsv for generate_review.py."""
    events = org.board.events()
    slots = list(org.board.slots(events).values())
    contests = [e for e in events if e["event"] == "tournament"]
    base = next(e for e in events if e["event"] == "org")["base"]
    measured = [e for e in contests if e["metric"] is not None]
    count = {o: sum(s["outcome"] == o for s in slots) for o in sorted({str(s["outcome"]) for s in slots})}

    columns = ["id", "timestamp", "agent", "hypothesis", "metric_before", "metric_after", "delta",
               "outcome", "cost_usd", "notes"]
    with open(org.root / "results.tsv", "w", newline="", encoding="utf-8") as f:
        out = csv.DictWriter(f, columns, delimiter="\t", extrasaction="ignore", restval="")
        out.writeheader()
        for s in slots:
            if s["outcome"]:
                out.writerow({**s, "id": s["slot"], "notes": s.get("error", ""),
                              "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(s["at"]))})

    lines = [f"# {contract['name']}: {org.tag}", "", f"Stopped: {reason}.", ""]
    if measured:
        first, last = measured[0]["base_metric"], measured[-1]["metric"]
        lines.append(f"**{contract['oracle']['metric']}: {first:g} -> {last:g}**, each side re-measured in "
                     "a clean worktree, not taken from the agents' own logs.")
    lines += [f"{len(slots)} experiments ({', '.join(f'{v} {k}' for k, v in count.items())}), "
              f"${org.board.spent(events):.2f} of ${contract['stops']['max_cost_usd']}.", "",
              "## Auto lane: on the champion branch", ""]
    log = git(org.repo, "log", "--reverse", "--format=- [ ] `%h` %s", f"{base}..{org.champion}")
    lines += [log or "Nothing beat the starting point.", "", "## Decision lane", "",
              f"- Ship it: `git merge {org.branch}`",
              f"- Drop it: `git branch -D {org.branch}`", ""]
    lines += ["| Round | Winner | Grafted from | Before | After | Entrants |", "|---|---|---|---|---|---|"]
    for e in contests:
        shown = ", ".join(f"{x['agent']} {x['metric'] if x['metric'] is not None else 'failed'}"
                          for x in e["entrants"])
        value = "" if e["metric"] is None else f"{e['metric']:g}"
        before = "" if e["metric"] is None else f"{e['base_metric']:g}"
        lines.append(f"| {e['round']} | {e['winner'] or 'none'} | "
                     f"{', '.join(g['agent'] for g in e['grafted'])} | {before} | {value} | {shown} |")
    if org.board.lessons():
        lines += ["", "## Program lane: lessons", "", org.board.lessons().strip()]
    path = org.root / "packet.md"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def status(args):
    org = Org(args)
    if not org.exists():
        raise Refused(f"no run called {args.tag}")
    events = org.board.events()
    slots = org.board.slots(events)
    metric = next((e["metric"] for e in reversed(events)
                   if e["event"] == "tournament" and e["metric"] is not None), None)
    say(f"{org.branch} at {org.champion[:9]}  metric {metric}  steps {len(slots)}  "
        f"spent ${org.board.spent(events):.2f}")
    say(org.board.digest())
    return OK


def clean(args):
    org = Org(args)
    if not org.root.exists():
        raise Refused(f"nothing at {org.root}")
    for path in [p for p in org.root.iterdir() if (p / ".git").is_file()]:
        org.drop_worktree(path)
    say(f"worktrees removed; board and packet stay in {org.root}")
    return OK


def main():
    parser = argparse.ArgumentParser(description="Run N autoresearch agents in parallel.")
    commands = parser.add_subparsers(dest="command", required=True)
    for name, func in (("run", run), ("status", status), ("clean", clean)):
        sub = commands.add_parser(name)
        sub.set_defaults(func=func)
        sub.add_argument("--workdir", default=".")
        sub.add_argument("--tag", required=True)
        if name == "run":
            sub.add_argument("--agents", type=int, default=4)
            sub.add_argument("--per-round", type=int, default=0,
                             help="steps per agent between tournaments (default: no_progress_after)")
            sub.add_argument("--link", action="append", default=[], metavar="PATH",
                             help="git-ignored path every worktree needs, such as node_modules or data")
            sub.add_argument("--resume", action="store_true")
            step.add_agent_arguments(sub)
    args = parser.parse_args()
    signal.signal(signal.SIGTERM, signal.default_int_handler)  # cron and systemd stop it cleanly
    try:
        sys.exit(args.func(args))
    except Refused as e:
        print(f"refused: {e}", file=sys.stderr)
        sys.exit(REFUSED)


if __name__ == "__main__":
    main()
