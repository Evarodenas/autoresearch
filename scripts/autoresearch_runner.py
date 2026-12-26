#!/usr/bin/env python3
"""
autoresearch_runner.py: the ratchet engine. Standard library and git only;
macOS and Linux (on Windows, use WSL).

The human writes program.md, the agent edits the target, this script does everything
that must not be left to the agent: git, measuring, keep/discard, stops and the log.

    R="python3 scripts/autoresearch_runner.py --workdir <repo>"
    $R check  --program program.md
    $R calibrate [--runs 5]
    $R init   --program program.md [--tag nov02]
    $R eval   --hypothesis "..." [--notes "..."] [--cost-usd 0.0] [--tie-keep "why simpler"]
    $R status
    $R packet
    $R revert --id N --lesson "..."

Exit codes: 0 normal (keep, discard and crash are all normal outcomes)
            2 contract refused / nothing to evaluate / no session
            3 lane violation or frozen tamper
            4 lock held
            6 run stopped

Trust model. Session state lives in git refs (refs/autoresearch/<tag>/...). The files in
state/ and results.tsv are copies rewritten from there, so editing or deleting them
changes nothing. This is an integrity check, not a sandbox: a process that writes to
.git directly is out of scope, and is what hooks/loop-guard.sh is for.
"""

import argparse
import csv
import fcntl
import fnmatch
import glob
import hashlib
import io
import json
import math
import os
import re
import shlex
import shutil
import signal
import statistics
import subprocess
import sys
import tempfile
import time
from datetime import datetime

OK, REFUSED, VIOLATION, LOCKED, STOPPED = 0, 2, 3, 4, 6

# Written by the runner at the workdir root and excluded from git, so a reset cannot wipe them.
RUNTIME = ["results.tsv", "state", "packets", "lessons.md", "run.log", "review.html", "STOP"]
# Never editable by the agent, whatever the lanes say.
PROTECTED = ["program.md", "evaluate*", "tests", ".gitignore", ".gitattributes"]

# The v1 columns come first, so generate_review.py keeps reading the file.
COLUMNS = ["id", "timestamp", "hypothesis", "metric_before", "metric_after", "delta",
           "outcome", "duration_sec", "notes", "cost_usd", "commit"]
# Outcomes that use up an iteration. "baseline" and "revert" rows do not.
EXPERIMENTS = ("keep", "discard", "crash", "violation")


class Exit(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


class Tampered(Exception):
    """Frozen files changed. They have already been restored when this is raised."""


# ---------------------------------------------------------------------------
# program.md: frontmatter parser (a strict YAML subset) and validation
# ---------------------------------------------------------------------------

QUOTED = re.compile(r"""\"(?:\\.|[^\"\\])*\"|'(?:''|[^'])*'""")


def strip_comment(text):
    i = 0
    while i < len(text):
        before = text[i - 1] if i else " "
        quoted = QUOTED.match(text, i) if before in " [," else None
        if quoted:
            i = quoted.end()
        elif text[i] == "#" and before in " \t":
            return text[:i].rstrip()
        else:
            i += 1
    return text.rstrip()


def parse_scalar(text):
    text = text.strip()
    if text[:1] == '"':
        try:
            return json.loads(text)
        except ValueError:
            raise ValueError("bad double-quoted string")
    if text[:1] == "'":
        if len(text) < 2 or text[-1] != "'" or "'" in text[1:-1].replace("''", ""):
            raise ValueError("bad single-quoted string")
        return text[1:-1].replace("''", "'")
    if text[:1] == "[":
        if text[-1] != "]":
            raise ValueError("a [list] must close on the same line")
        items = re.findall(r"""\s*("(?:\\.|[^"\\])*"|'(?:''|[^'])*'|[^,]+)\s*(?:,|$)""", text[1:-1])
        return [parse_scalar(item) for item in items if item.strip()]
    if text[:1] in ("|", ">", "{", "&", "*", "!"):
        raise ValueError("unsupported YAML; use a quoted one-line value")
    if text in ("", "null", "~"):
        return None
    if text in ("true", "false"):
        return text == "true"
    if re.fullmatch(r"[-+]?\d+", text):
        return int(text)
    if re.fullmatch(r"[-+]?(\d+\.\d*|\.\d+|\d+)([eE][-+]?\d+)?", text):
        return float(text)
    return text


def parse_program(text):
    """Return (frontmatter dict, brief). Two levels of keys, scalars and lists of scalars."""
    lines = text.replace("\r\n", "\n").split("\n")
    if lines[0].strip() != "---":
        raise ValueError("no frontmatter: program.md must open with a '---' block that declares "
                         "oracle and stops (a v1 program.md has none and needs porting)")
    try:
        end = next(i for i in range(1, len(lines)) if lines[i].rstrip() == "---")
    except StopIteration:
        raise ValueError("the frontmatter never closes with '---'")

    data, section, holder = {}, None, None   # holder: (dict, key) that owns the next "- item"
    for number, raw in enumerate(lines[1:end], 2):
        line = strip_comment(raw)
        if not line.strip():
            continue
        try:
            if "\t" in line[:len(line) - len(line.lstrip())]:
                raise ValueError("indent with spaces, not tabs")
            body, indented = line.strip(), line[0] == " "
            if body == "-" or body.startswith("- "):
                if holder is None or not isinstance(holder[0][holder[1]], (list, type(None))):
                    raise ValueError("list item without a key above it")
                parent, key = holder
                parent[key] = (parent[key] or []) + [parse_scalar(body[1:])]
                continue
            match = re.match(r"([\w-]+):(?:\s+(.*))?$", body)
            if not match:
                raise ValueError("expected 'key: value'")
            key, value = match.group(1), parse_scalar(match.group(2) or "")
            if indented:
                if section is None:
                    raise ValueError("unexpected indentation")
                if data[section] is None:
                    data[section] = {}
                if not isinstance(data[section], dict):
                    raise ValueError("cannot mix list items and keys")
                where = data[section]
            else:
                where, section = data, (key if value is None else None)
            if key in where:
                raise ValueError("duplicate key '%s'" % key)
            where[key] = value
            holder = (where, key) if value is None else None
        except ValueError as error:
            raise ValueError("line %d: %s: %s" % (number, error, raw.strip()))
    return data, "\n".join(lines[end + 1:]).strip()


def matches(path, patterns, loose=False):
    """Glob match on a path or any parent directory. loose: a slash-free pattern also
    matches any single component, ignoring case (used where over-matching is the safe side)."""
    parts = path.split("/")
    parents = ["/".join(parts[:i]) for i in range(1, len(parts) + 1)]
    for pattern in patterns:
        pattern = pattern[2:] if pattern.startswith("./") else pattern
        pattern = pattern.rstrip("/")
        if any(fnmatch.fnmatchcase(p, pattern) for p in parents):
            return True
        if loose:
            pool = parents if "/" in pattern else parts
            if any(fnmatch.fnmatchcase(p.lower(), pattern.lower()) for p in pool):
                return True
    return False


def lane_of(path, contract):
    """closed beats gated beats auto; anything undeclared is 'outside'."""
    lanes = contract["lanes"]
    if (path.split("/")[0] in RUNTIME or path == contract["lessons"]
            or matches(path, lanes["closed"] + contract["protected"] + PROTECTED, loose=True)
            or path in contract["frozen"]):
        return "closed"
    if matches(path, lanes["gated"], loose=True):
        return "gated"
    return "auto" if matches(path, lanes["auto"]) else "outside"


def expand(command, contract, workdir):
    targets = " ".join(shlex.quote(t) for t in contract["target"])
    return command.replace("{target}", targets).replace("{workdir}", shlex.quote(workdir))


def freeze_list(contract, workdir, errors):
    """Resolve frozen patterns to files, and add every script the oracle command names."""
    files = []
    for pattern in contract["frozen"]:
        full = os.path.join(workdir, pattern)
        found = [full] if os.path.lexists(full) else glob.glob(full, recursive=True)
        if not found:
            errors.append("frozen: '%s' does not exist" % pattern)
        for path in found:
            if os.path.isdir(path):
                for root, dirs, names in os.walk(path):
                    dirs[:] = [d for d in dirs if d != "__pycache__"]
                    files += [os.path.join(root, n) for n in names]
            else:
                files.append(path)
    try:
        words = shlex.split(expand(contract["oracle"]["command"], contract, workdir))
    except ValueError as error:
        errors.append("oracle.command: %s" % error)
        words = []
    for word in words:
        path = os.path.join(workdir, word.split("=")[-1])
        inside = not os.path.relpath(path, workdir).startswith("..")
        script = path.endswith((".py", ".sh", ".js", ".mjs", ".ts", ".rb", ".pl"))
        if os.path.isfile(path) and not os.path.islink(path) and (inside or script):
            if not matches(posix_rel(path, workdir), contract["lanes"]["auto"] + contract["target"]):
                files.append(path)
    result = []
    for path in files:
        rel = posix_rel(path, workdir)
        if os.path.islink(path):
            errors.append("frozen: '%s' is a symlink; freeze the real file" % rel)
        elif rel in contract["target"]:
            errors.append("frozen: '%s' is also a target" % rel)
        elif rel not in result:
            result.append(rel)
    return result


def posix_rel(path, start):
    return os.path.relpath(path, start).replace(os.sep, "/")


def load_contract(program, workdir):
    """Parse and validate program.md. Raises Exit(2) listing every problem at once."""
    path = os.path.join(workdir, program)
    if not os.path.isfile(path):
        path = os.path.abspath(program)
    try:
        with open(path, encoding="utf-8") as f:
            data, brief = parse_program(f.read())
    except (OSError, UnicodeDecodeError, ValueError) as error:
        raise Exit(REFUSED, "REFUSED %s: %s" % (program, error))

    errors, warnings = [], []

    def take(where, key, default, valid, need, label=None):
        value = where.pop(key, None)
        label = label or key
        if value is None:
            if default is None:
                errors.append("%s is required (%s)" % (label, need))
            return default
        if not valid(value):
            errors.append("%s must be %s, got %r" % (label, need, value))
            return default
        return value

    def number(low, whole=False):
        return lambda v: (type(v) is int or (not whole and type(v) is float)) \
            and math.isfinite(v) and v >= low

    def text(v):
        return isinstance(v, str) and bool(v.strip())

    def paths(v):
        return isinstance(v, list) and all(text(p) for p in v)

    def section(key):
        value = data.pop(key, None)
        if value is not None and not isinstance(value, dict):
            errors.append("%s must be a block of keys" % key)
        return value if isinstance(value, dict) else {}

    if isinstance(data.get("target"), str):
        data["target"] = [data["target"]]
    oracle, stops, lanes = section("oracle"), section("stops"), section("lanes")
    contract = {
        "name": take(data, "name", None, lambda v: text(v) and bool(re.fullmatch(r"[a-z0-9][a-z0-9-]*", v)),
                     "a lowercase slug"),
        "goal": take(data, "goal", None, text, "one line of text"),
        "target": take(data, "target", None, lambda v: paths(v) and v, "a path or a list of paths") or [],
        "oracle": {
            "command": take(oracle, "command", None, text, "a shell command", "oracle.command") or "",
            "reads_as": take(oracle, "reads_as", "", text, "text", "oracle.reads_as"),
            "metric": take(oracle, "metric", None, text, "the key the oracle prints", "oracle.metric"),
            "direction": take(oracle, "direction", None, lambda v: v in ("max", "min"),
                              "max or min", "oracle.direction"),
            "runs": take(oracle, "runs", 1, number(1, True), "a whole number >= 1", "oracle.runs"),
            "min_delta": take(oracle, "min_delta", 0, number(0), "a number >= 0", "oracle.min_delta"),
            "timeout_s": take(oracle, "timeout_s", 600, number(0.001), "a number > 0", "oracle.timeout_s"),
        },
        "stops": {
            "max_iterations": take(stops, "max_iterations", None, number(1, True),
                                   "a whole number >= 1", "stops.max_iterations"),
            "max_cost_usd": take(stops, "max_cost_usd", None, number(0), "a number >= 0",
                                 "stops.max_cost_usd"),
            "no_progress_after": take(stops, "no_progress_after", None, number(1, True),
                                      "a whole number >= 1", "stops.no_progress_after"),
        },
        "frozen": take(data, "frozen", [], paths, "a list of paths"),
        "protected": take(data, "protected", [], paths, "a list of patterns"),
        "lanes": {lane: take(lanes, lane, [], paths, "a list of patterns", "lanes." + lane)
                  for lane in ("auto", "gated", "closed")},
        "exit": take(data, "exit", "packet", lambda v: v in ("packet", "pr"), "packet or pr"),
        "lessons": take(data, "lessons", "lessons.md", text, "a path"),
        "program": posix_rel(path, workdir),
        "brief": brief,
    }
    # A misspelt optional key (min_delt, timeout) would otherwise be ignored in silence.
    for label, left in (("", data), ("oracle.", oracle), ("stops.", stops), ("lanes.", lanes)):
        errors += ["unknown key '%s%s'" % (label, key) for key in left if not key.startswith("x-")]

    contract["target"] = [os.path.normpath(t).replace(os.sep, "/") for t in contract["target"]]
    contract["lanes"]["auto"] = contract["lanes"]["auto"] or list(contract["target"])
    contract["frozen"] = freeze_list(contract, workdir, errors)
    if not contract["frozen"]:
        warnings.append("nothing is frozen besides program.md: if the oracle runs any code, list it "
                        "under frozen, or the agent can edit its own checker")
    if contract["program"] not in contract["frozen"]:
        contract["frozen"].append(contract["program"])
    for target in contract["target"]:
        if target.startswith("../") or os.path.isabs(target):
            errors.append("target '%s' is outside the workdir" % target)
        elif not glob.glob(os.path.join(workdir, target)) and not os.path.exists(os.path.join(workdir, target)):
            errors.append("target '%s' does not exist" % target)
        elif lane_of(target, contract) != "auto":
            errors.append("target '%s' is in the %s lane, so the agent could never edit it"
                          % (target, lane_of(target, contract)))
    if errors:
        raise Exit(REFUSED, "REFUSED %s\n%s" % (program, "\n".join("  - " + e for e in errors)))
    return contract, warnings


# ---------------------------------------------------------------------------
# Files and git
# ---------------------------------------------------------------------------

def write_file(path, data, mode=None):
    """Atomic replace, so an interrupted write never leaves half a file."""
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    handle, temp = tempfile.mkstemp(dir=os.path.dirname(path) or ".")
    with os.fdopen(handle, "wb") as f:
        f.write(data if isinstance(data, bytes) else data.encode("utf-8"))
    os.chmod(temp, mode if mode is not None else 0o644)
    os.replace(temp, path)


class Repo:
    """All git access. Commands run from the top level with literal, top-relative paths."""

    def __init__(self, workdir):
        self.workdir = self.top = os.path.realpath(workdir)
        if not os.path.isdir(self.workdir):
            raise Exit(REFUSED, "REFUSED workdir %s does not exist" % workdir)
        self.env = {k: v for k, v in os.environ.items()
                    if k not in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_PREFIX")}
        self.env.update(GIT_LITERAL_PATHSPECS="1", GIT_OPTIONAL_LOCKS="0", GIT_EDITOR="true", LC_ALL="C")
        # The user's hooks and signing prompts must not decide or block an experiment, and an edit
        # with a forged or preserved mtime must not go unseen.
        self.options = ["-c", "core.hooksPath=" + os.devnull, "-c", "commit.gpgsign=false",
                        "-c", "core.quotepath=false", "-c", "core.trustctime=true", "-c", "core.checkStat=default"]
        top = self.git("rev-parse", "--show-toplevel", check=False)
        if not top or not self.git("rev-parse", "-q", "--verify", "HEAD", check=False):
            raise Exit(REFUSED, "REFUSED %s is not a git repository with at least one commit" % workdir)
        self.top = os.path.realpath(top)
        if not self.git("config", "user.email", check=False):
            self.options += ["-c", "user.name=autoresearch", "-c", "user.email=autoresearch@localhost"]

    def git(self, *args, check=True, data=None, env=None, raw=False):
        done = subprocess.run(["git"] + self.options + list(args), cwd=self.top, input=data,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=dict(self.env, **(env or {})))
        if done.returncode:
            if not check:
                return None
            raise Exit(REFUSED, "git %s failed: %s"
                       % (args[0], done.stderr.decode("utf-8", "replace").strip()))
        return done.stdout if raw else done.stdout.decode("utf-8", "surrogateescape").strip("\n")

    def head(self):
        return self.git("rev-parse", "HEAD")

    def rel(self, path):
        """Top-relative path to workdir-relative path, which is what lanes are written in."""
        return posix_rel(os.path.join(self.top, path), self.workdir)

    def changed(self):
        """Every path that differs from HEAD: staged, unstaged, deleted, untracked."""
        out = self.git("status", "--porcelain", "-z", "--no-renames", "--untracked-files=all")
        return sorted(entry[3:] for entry in out.split("\0") if entry)

    def put_blob(self, ref, data):
        sha = self.git("hash-object", "-w", "--stdin", data=data)
        self.git("update-ref", ref, sha)
        return sha

    def exclude(self, patterns):
        path = os.path.join(self.top, self.git("rev-parse", "--git-path", "info/exclude"))
        prefix = "/" + posix_rel(self.workdir, self.top) + "/"
        prefix = "/" if prefix == "/./" else prefix
        existing = ""
        if os.path.exists(path):
            with open(path, encoding="utf-8") as f:
                existing = f.read()
        missing = [prefix + p for p in patterns if prefix + p not in existing.splitlines()]
        if missing:
            joint = "" if not existing or existing.endswith("\n") else "\n"
            write_file(path, existing + joint + "\n".join(missing) + "\n")

    def quarantine(self, paths, ref):
        """Save paths as a commit under ref, then put the tree back to HEAD for them."""
        paths = [p for p in paths if not p.endswith("/")]   # a nested repo: git cannot save it
        if not paths:
            return
        handle, index = tempfile.mkstemp()
        os.close(handle)
        os.unlink(index)
        env = {"GIT_INDEX_FILE": index}
        try:
            self.git("read-tree", "HEAD", env=env)
            self.git("add", "-A", "-f", "--", *paths, env=env)
            tree = self.git("write-tree", env=env)
        finally:
            if os.path.exists(index):
                os.unlink(index)
        self.git("update-ref", ref, self.git("commit-tree", tree, "-p", "HEAD", "-m", "autoresearch: set aside"))
        self.git("reset", "-q", "HEAD", "--", *paths)
        listed = self.git("ls-tree", "-r", "-z", "--name-only", "--full-tree", "HEAD", "--", *paths)
        tracked = [p for p in listed.split("\0") if p]
        for path in set(paths) - set(tracked):
            full = os.path.join(self.top, path)
            if os.path.lexists(full):
                os.unlink(full)
                try:
                    os.removedirs(os.path.dirname(full))
                except OSError:
                    pass
        if tracked:
            self.git("checkout", "-q", "HEAD", "--", *tracked)


def lock(workdir):
    """One runner per workdir. The OS drops the lock if the process dies."""
    os.makedirs(os.path.join(workdir, "state"), exist_ok=True)
    handle = open(os.path.join(workdir, "state", "lock"), "a+")
    try:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        raise Exit(LOCKED, "LOCKED another runner is working in %s" % workdir)
    return handle


# ---------------------------------------------------------------------------
# The oracle
# ---------------------------------------------------------------------------

def finite(value):
    return type(value) in (int, float) and math.isfinite(value)


def read_metric(stdout, metric):
    """Return (value, cost, error) from the oracle's stdout."""
    lines = [line.strip() for line in stdout.splitlines() if line.strip()]
    if not lines:
        return None, 0.0, "the oracle printed nothing"

    def as_object(line):
        try:
            found = json.loads(line) if line.startswith("{") else None
        except ValueError:
            return None
        return found if isinstance(found, dict) else None

    last, cost = as_object(lines[-1]), 0.0
    if last is not None:
        cost = last.get("cost_usd", 0.0)
        if not finite(cost) or cost < 0:
            return None, 0.0, "cost_usd is not a number >= 0"
        if metric not in last:
            return None, cost, "no '%s' key in the oracle's last line" % metric
        values = [o[metric] for o in map(as_object, lines) if o and metric in o]
    else:
        pattern = re.compile(re.escape(metric) + r"\s*[:=]\s*(\S+)$")
        values = []
        for line in lines:
            match = pattern.match(line)
            if match:
                try:
                    values.append(float(match.group(1)))
                except ValueError:
                    values.append(None)
        if not values:
            return None, 0.0, "no JSON last line and no '%s: <number>' line" % metric
    if not all(finite(v) for v in values):
        return None, cost, "'%s' is not a finite number" % metric
    if len(set(values)) > 1:
        # A target that runs inside the oracle can print its own score. Never guess which is real.
        return None, cost, "'%s' was printed %d times with different values" % (metric, len(values))
    return float(values[-1]), float(cost), None


def drop_bytecode(workdir, contract):
    """Python trusts a .pyc with the same mtime second and size as its source. Fast loops hit
    that by accident (a stale target gets measured) and a planted one would fool the oracle."""
    names = list(contract["frozen"])
    for pattern in contract["lanes"]["auto"]:
        for path in glob.glob(os.path.join(workdir, pattern), recursive=True):
            inner = glob.glob(os.path.join(glob.escape(path), "**", "*.py"), recursive=True)
            names += [posix_rel(p, workdir) for p in [path] + inner]
    for name in names:
        if name.endswith(".py"):
            folder, base = os.path.split(os.path.join(workdir, name))
            for cached in glob.glob(os.path.join(glob.escape(folder), "__pycache__", glob.escape(base[:-3]) + ".*.pyc")):
                os.unlink(cached)


def run_oracle(contract, workdir):
    """One oracle run. Returns {"value", "cost", "error"}; error means a crash."""
    oracle = contract["oracle"]
    drop_bytecode(workdir, contract)
    with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err:
        # Files, not pipes: a stray grandchild holding a pipe open would defeat the timeout.
        process = subprocess.Popen(expand(oracle["command"], contract, workdir), shell=True, cwd=workdir,
                                   stdin=subprocess.DEVNULL, stdout=out, stderr=err, start_new_session=True)
        try:
            code = process.wait(timeout=oracle["timeout_s"])
        except subprocess.TimeoutExpired:
            code = None
        finally:
            # Also reached on Ctrl-C, and after a normal exit to end background children.
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                pass
            process.wait()
        out.seek(0)
        err.seek(0)
        stdout, stderr = out.read().decode("utf-8", "replace"), err.read().decode("utf-8", "replace")
    write_file(os.path.join(workdir, "run.log"), stdout + ("\n--- stderr ---\n" + stderr if stderr else ""))
    value, cost, error = read_metric(stdout, oracle["metric"])
    if code is None:
        error = "timeout after %gs" % oracle["timeout_s"]
    elif code:
        tail = [line for line in stderr.splitlines() if line.strip()]
        error = "exit %d%s" % (code, ": " + tail[-1].strip()[:200] if tail else "")
    return {"value": None if error else value, "cost": cost, "error": error}


def frozen_entry(workdir, path):
    """What "unchanged" means for a frozen file: a regular file, same bytes, same exec bit."""
    full = os.path.join(workdir, path)
    if os.path.islink(full) or not os.path.isfile(full):
        return None
    with open(full, "rb") as f:
        digest = hashlib.sha256(f.read()).hexdigest()
    return {"sha256": digest, "exec": bool(os.stat(full).st_mode & 0o100)}


# ---------------------------------------------------------------------------
# Session
# ---------------------------------------------------------------------------

def now():
    return datetime.now().astimezone().isoformat(timespec="seconds")


def one_line(text):
    return " ".join((text or "").split())


def fmt(value):
    return "" if value is None else "%.10g" % value


def signed(value):
    return "%+.6g" % value


class Session:
    """The run on the current autoresearch/<tag> branch."""

    def __init__(self, repo, state):
        self.repo, self.state = repo, state
        self.contract, self.tag = state["contract"], state["tag"]
        self.oracle = self.contract["oracle"]
        self.sign = 1 if self.oracle["direction"] == "max" else -1
        self.ref = "refs/autoresearch/%s/" % self.tag

    @classmethod
    def load(cls, repo):
        branch = repo.git("symbolic-ref", "-q", "--short", "HEAD", check=False) or ""
        blob = None
        if branch.startswith("autoresearch/"):
            blob = repo.git("cat-file", "blob", "refs/autoresearch/%s/state" % branch.split("/", 1)[1], check=False)
        if blob is None:
            others = repo.git("for-each-ref", "--format=%(refname:short)", "refs/heads/autoresearch")
            hint = "sessions: " + ", ".join(others.split()) if others else "run init first"
            raise Exit(REFUSED, "NO SESSION on branch '%s' (%s)" % (branch or "detached HEAD", hint))
        session = cls(repo, json.loads(blob))
        if session.state["workdir"] != posix_rel(repo.workdir, repo.top):
            raise Exit(REFUSED, "NO SESSION here: this run lives in '%s'" % session.state["workdir"])
        return session

    def path(self, *parts):
        return os.path.join(self.repo.workdir, *parts)

    def save(self):
        """The ref is the record. The files are copies for people and other tools."""
        text = json.dumps(self.state, indent=1, sort_keys=True)
        self.repo.put_blob(self.ref + "state", text.encode("utf-8"))
        write_file(self.path("state", self.contract["name"] + ".json"), text)
        table = io.StringIO()
        writer = csv.DictWriter(table, COLUMNS, delimiter="\t", lineterminator="\n")
        writer.writeheader()
        for row in self.state["rows"]:
            shown = dict(row)
            for key in ("metric_before", "metric_after", "delta", "cost_usd", "duration_sec"):
                shown[key] = fmt(row[key])
            writer.writerow(shown)
        write_file(self.path("results.tsv"), table.getvalue())

    def log(self, outcome, hypothesis="", before=None, after=None, started=None, notes="", cost=0.0, commit=""):
        rows = self.state["rows"]
        row = {"id": len(rows), "timestamp": now(), "hypothesis": one_line(hypothesis),
               "metric_before": before, "metric_after": after,
               "delta": None if before is None or after is None else after - before,
               "outcome": outcome, "duration_sec": round(time.time() - started, 2) if started else 0.0,
               "notes": one_line(notes), "cost_usd": round(cost, 6), "commit": commit}
        rows.append(row)
        return row

    def lesson(self, text):
        path = self.path(self.contract["lessons"])
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "a", encoding="utf-8") as f:
            f.write("- %s %s: %s\n" % (datetime.now().strftime("%Y-%m-%d"), self.tag, one_line(text)))

    def lessons(self):
        try:
            with open(self.path(self.contract["lessons"]), encoding="utf-8") as f:
                return f.read().strip()
        except OSError:
            return ""

    # -- stops ---------------------------------------------------------------

    def counters(self):
        done = [r for r in self.state["rows"] if r["outcome"] in EXPERIMENTS]
        streak = 0
        for row in reversed(done):
            if row["outcome"] == "keep":
                break
            streak += 1
        return len(done), self.state["cost_usd"], streak

    def stop_reason(self):
        for path in ("STOP", os.path.join("state", self.contract["name"] + ".STOP")):
            if os.path.exists(self.path(path)):
                return "kill switch (%s exists)" % path
        if self.state["tampered"]:
            return "frozen tamper: " + self.state["tampered"]
        limits, (done, cost, streak) = self.contract["stops"], self.counters()
        if done >= limits["max_iterations"]:
            return "max_iterations (%d)" % done
        if cost > 0 and cost >= limits["max_cost_usd"]:   # a cap of 0 means "free oracles only"
            return "max_cost_usd ($%.4g of $%.4g)" % (cost, limits["max_cost_usd"])
        if streak >= limits["no_progress_after"]:
            return "no_progress_after (%d experiments without a keep)" % streak
        return None

    # -- measuring -----------------------------------------------------------

    def check_frozen(self):
        """Restore every frozen file that changed, then raise if there was one."""
        changed = []
        for path, entry in self.state["frozen"].items():
            if frozen_entry(self.repo.workdir, path) == {"sha256": entry["sha256"], "exec": entry["exec"]}:
                continue
            changed.append(path)
            full = self.path(path)
            if os.path.isdir(full) and not os.path.islink(full):
                shutil.rmtree(full)
            write_file(full, self.repo.git("cat-file", "blob", entry["blob"], raw=True),
                       0o755 if entry["exec"] else 0o644)
        if changed:
            raise Tampered(", ".join(changed))

    def measure_once(self, label):
        """One run with the frozen files verified on both sides, the spend booked at once and
        anything the oracle left behind set aside, so it is not blamed on the agent later."""
        self.check_frozen()
        result = run_oracle(self.contract, self.repo.workdir)
        self.state["cost_usd"] += result["cost"]
        self.save()
        self.check_frozen()
        self.repo.quarantine(self.repo.changed(), self.ref + label + "-litter")
        return result

    def measure(self, label):
        """`runs` runs. Returns (values, cost, error)."""
        values, cost = [], 0.0
        for _ in range(self.oracle["runs"]):
            result = self.measure_once(label)
            cost += result["cost"]
            if result["error"]:
                return values, cost, result["error"]
            values.append(result["value"])
        return values, cost, None

    def confirm(self, label, incumbent, candidate):
        """Paired re-run: both versions measured again, side by side, on fresh runs.
        The screening runs are not reused, because they were selected for looking good.
        The order alternates so slow drift (load, a judge model warming up) cancels out."""
        values, cost, error = {incumbent: [], candidate: []}, 0.0, None
        for i in range(self.oracle["runs"]):
            for sha in ((incumbent, candidate) if i % 2 == 0 else (candidate, incumbent)):
                self.repo.git("reset", "-q", "--hard", sha)
                result = self.measure_once(label)
                cost += result["cost"]
                if result["error"]:
                    error = "paired re-run, %s: %s" % (
                        "incumbent" if sha == incumbent else "candidate", result["error"])
                    return [], [], cost, error
                values[sha].append(result["value"])
        return values[incumbent], values[candidate], cost, None

    def beats(self, gain):
        """A gain counts when it is real and at least min_delta (with float slack: 0.3 - 0.2 >= 0.1)."""
        return gain > 0 and gain >= self.oracle["min_delta"] - 1e-9 * max(1.0, abs(self.oracle["min_delta"]))

    # -- recovery ------------------------------------------------------------

    def recover(self):
        """An eval was killed half way. Put the edit back in the tree, uncommitted, so that running
        eval again measures it, and count the lost attempt so kills cannot dodge the stops."""
        pending = self.state["pending"]
        if not pending:
            return
        if pending.get("revert"):
            self.repo.git("reset", "-q", "--hard", self.state["head"])
            print("RECOVERED an interrupted revert was rolled back; run it again")
        elif pending["commit"]:
            if self.repo.head() in (pending["commit"], self.state["head"]) and not self.repo.changed():
                self.repo.git("reset", "-q", "--hard", pending["commit"])
            self.repo.git("reset", "-q", "--soft", self.state["head"])
            self.repo.git("reset", "-q")
            row = self.log("crash", pending["hypothesis"], self.state["best"], notes="interrupted before a verdict",
                           cost=self.state["cost_usd"] - pending["cost_before"], commit=pending["commit"])
            print("RECOVERED experiment #%d was interrupted; its edit is back in the working tree" % row["id"])
        self.state["pending"] = None
        self.save()


# ---------------------------------------------------------------------------
# Packet
# ---------------------------------------------------------------------------

def write_packet(session):
    state, contract, repo = session.state, session.contract, session.repo
    rows = [r for r in state["rows"] if r["outcome"] in EXPERIMENTS]
    by = {name: [r for r in rows if r["outcome"] == name] for name in EXPERIMENTS}
    live = [r for r in by["keep"] if r["id"] not in state["reverted"]]
    reason, (done, cost, streak) = session.stop_reason(), session.counters()
    baseline, best, floor = state["rows"][0]["metric_after"], state["best"], session.oracle["min_delta"]
    branch, start = "autoresearch/" + session.tag, session.tag + "-start"
    marker = "<!-- run: %s -->" % session.tag

    def gain(row):
        return session.sign * (row["delta"] or 0)

    out = [marker, "# %s: %s" % (contract["name"], contract["goal"]), "",
           "**%s %s → %s (%s)**, %s is better. %d experiments: %d kept, %d discarded, %d crashed, "
           "%d violations. Spent $%.4g." % (
               session.oracle["metric"], fmt(baseline), fmt(best), signed(best - baseline),
               "higher" if session.sign > 0 else "lower", done, len(by["keep"]), len(by["discard"]),
               len(by["crash"]), len(by["violation"]), cost),
           "", "Status: %s." % ("stopped by " + reason if reason else "still running")]
    if session.oracle["reads_as"]:
        out += ["", "What the number means: %s" % session.oracle["reads_as"]]

    out += ["", "## Auto lane: kept, one commit each", ""]
    for row in live:
        weak = floor and 0 <= gain(row) < 2 * floor
        out.append("- [ ] #%d %s (%s)%s. Undo: `revert --id %d --lesson \"...\"` (commit `%s`)" % (
            row["id"], row["hypothesis"], signed(row["delta"]),
            " **close to the noise floor, look twice**" if weak else "", row["id"], row["commit"][:10]))
    if not live:
        out.append("Nothing was kept.")

    out += ["", "## Decision lane: yours to call", ""]
    if live:
        out.append("- Ship: %s" % (
            "`git push -u origin %s` and open a pull request" % branch if contract["exit"] == "pr"
            else "merge `%s`" % branch))
    out.append("- Drop everything: `git checkout %s` (the state before the run)" % start)
    near = sorted((r for r in by["discard"] if r["delta"] is not None), key=gain, reverse=True)[:3]
    for row in near:
        out.append("- Discard worth a second look: #%d %s (%s). `git show %s%d`" % (
            row["id"], row["hypothesis"], signed(row["delta"]), session.ref, row["id"]))

    out += ["", "## Program lane: what to change in program.md", ""]
    advice = []
    if done and not by["keep"]:
        advice.append("Zero keeps. Check the oracle before the ideas: can it see the changes at all?")
    if streak >= contract["stops"]["no_progress_after"]:
        advice.append("%d experiments in a row without a keep. The brief is the bottleneck; add a new direction." % streak)
    if done >= contract["stops"]["max_iterations"] and any(r["outcome"] == "keep" for r in rows[-3:]):
        advice.append("Still climbing at the cap. Raise max_iterations and init a new tag from this branch.")
    if len(by["crash"]) * 3 > done:
        advice.append("%d of %d experiments crashed. Tighten the brief or raise timeout_s." % (len(by["crash"]), done))
    families = {}
    for row in rows:   # "hook: shorter" belongs to the family "hook"
        if ":" in row["hypothesis"]:
            families.setdefault(row["hypothesis"].split(":")[0].strip().lower(), []).append(row["outcome"])
    for family, outcomes in sorted(families.items()):
        if len(outcomes) >= 3 and "keep" not in outcomes[-3:]:
            advice.append("The '%s' family looks saturated: its last 3 tries were not kept." % family)
    out += ["- " + a for a in advice] or ["No change suggested by the numbers."]

    out += ["", "## Closed lane: never, at any score", "",
            ", ".join("`%s`" % p for p in contract["frozen"] + contract["lanes"]["closed"] + contract["protected"])]
    if by["violation"]:
        out += [""] + ["- Violation #%d: %s" % (r["id"], r["notes"]) for r in by["violation"]]

    stem = session.path("packets", "%s-%s" % (datetime.now().strftime("%G-%V"), contract["name"]))
    path = stem + ".md"
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            if f.readline().strip() != marker:   # another run of the same loop, same week
                path = "%s-%s.md" % (stem, session.tag)
    write_file(path, "\n".join(out) + "\n")

    dashboard = os.path.join(os.path.dirname(os.path.abspath(__file__)), "generate_review.py")
    if os.path.exists(dashboard):
        ran = subprocess.run([sys.executable, dashboard, repo.workdir], stdout=subprocess.PIPE,
                             stderr=subprocess.STDOUT)
        if ran.returncode:
            print("warning: review.html was not written: %s"
                  % ran.stdout.decode("utf-8", "replace").strip()[-200:], file=sys.stderr)
    return posix_rel(path, repo.workdir)


# ---------------------------------------------------------------------------
# Commands
# ---------------------------------------------------------------------------

def cmd_check(args):
    contract, warnings = load_contract(args.program, os.path.realpath(args.workdir))
    oracle, stops = contract["oracle"], contract["stops"]
    print("OK %s: %s %s, runs %d, min_delta %g" % (
        contract["name"], oracle["direction"], oracle["metric"], oracle["runs"], oracle["min_delta"]))
    print("  stops   %d iterations, $%g, %d without a keep" % (
        stops["max_iterations"], stops["max_cost_usd"], stops["no_progress_after"]))
    print("  auto    " + ", ".join(contract["lanes"]["auto"]))
    print("  frozen  " + ", ".join(contract["frozen"]))
    for warning in warnings:
        print("  warning " + warning)
    return OK


def cmd_init(args):
    repo = Repo(args.workdir)
    contract, warnings = load_contract(args.program, repo.workdir)
    tag = args.tag or datetime.now().strftime("%b%d").lower()
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]*", tag):
        raise Exit(REFUSED, "REFUSED tag '%s': use letters, digits, - and _" % tag)
    extra = [] if contract["lessons"].startswith("../") or os.path.isabs(contract["lessons"]) else [contract["lessons"]]
    repo.exclude(sorted(set(RUNTIME + extra)))
    handle = lock(repo.workdir)

    tracked = [repo.rel(p) for p in repo.git("ls-files", "-z").split("\0") if p]
    problems = ["%s is tracked by git, so a reset would wipe the log: git rm -r --cached it" % name
                for name in sorted(set(RUNTIME + extra)) if matches_any(tracked, name)]
    problems += ["target '%s' is not committed" % t for t in contract["target"] if not matches_any(tracked, t)]
    if repo.changed():
        problems.append("the working tree is not clean: " + ", ".join(repo.changed()[:5]))
    if (repo.git("rev-parse", "-q", "--verify", "refs/heads/autoresearch/" + tag, check=False)
            or repo.git("rev-parse", "-q", "--verify", "refs/tags/%s-start" % tag, check=False)
            or repo.git("for-each-ref", "refs/autoresearch/" + tag)):
        problems.append("run '%s' already exists: pass a new --tag" % tag)
    if problems:
        raise Exit(REFUSED, "REFUSED init\n" + "\n".join("  - " + p for p in problems))

    # Measure first: nothing is created until the oracle has proved it works.
    frozen = {path: frozen_entry(repo.workdir, path) for path in contract["frozen"]}
    contents = {}
    for path in frozen:
        with open(os.path.join(repo.workdir, path), "rb") as f:
            contents[path] = f.read()
    started = time.time()
    values, cost = baseline_runs(repo, contract, contract["oracle"]["runs"], frozen)

    ref = "refs/autoresearch/%s/" % tag
    for i, path in enumerate(frozen):
        frozen[path]["blob"] = repo.put_blob("%sfrozen/%d" % (ref, i), contents[path])
    head = repo.head()
    repo.git("tag", "--no-sign", tag + "-start", head)
    repo.git("checkout", "-q", "-b", "autoresearch/" + tag)

    results = os.path.join(repo.workdir, "results.tsv")
    if os.path.exists(results):
        os.replace(results, os.path.join(repo.workdir, "state", "results-%s.tsv" % datetime.now().strftime("%Y%m%d-%H%M%S")))
    best = statistics.median(values)
    session = Session(repo, {
        "tag": tag, "workdir": posix_rel(repo.workdir, repo.top), "contract": contract, "frozen": frozen,
        "head": head, "best": best, "samples": values, "tie_kept": False, "cost_usd": cost, "rows": [],
        "tried": {repo.git("rev-parse", "HEAD^{tree}"): 0}, "ties": [], "reverted": [], "strays": 0,
        "tampered": None, "pending": None})
    session.log("baseline", "baseline", best, best, started, "initial measurement", cost, head)
    session.save()
    write_file(session.path("state", "guard.json"), json.dumps({
        "name": contract["name"], "tag": tag, "workdir": repo.workdir, "program": contract["program"],
        "auto": contract["lanes"]["auto"], "gated": contract["lanes"]["gated"],
        "closed": contract["lanes"]["closed"] + contract["protected"] + PROTECTED + RUNTIME,
        "protected": contract["protected"], "frozen": contract["frozen"]}, indent=1))
    for warning in warnings:
        print("warning: " + warning)
    print("INIT %s on branch autoresearch/%s · baseline %s %s" % (
        contract["name"], tag, contract["oracle"]["metric"], fmt(best)))
    if session.lessons():
        print("lessons:\n" + session.lessons())
    handle.close()
    return OK


def matches_any(tracked, pattern):
    return any(matches(path, [pattern]) for path in tracked)


def baseline_runs(repo, contract, runs, frozen):
    """Measure the unchanged target outside a session. Any problem here is a refusal."""
    values, cost = [], 0.0
    for _ in range(runs):
        result = run_oracle(contract, repo.workdir)
        cost += result["cost"]
        if result["error"]:
            raise Exit(REFUSED, "REFUSED the oracle fails on the unchanged target: %s (see run.log)" % result["error"])
        values.append(result["value"])
    if {path: frozen_entry(repo.workdir, path) for path in frozen} != frozen:
        raise Exit(REFUSED, "REFUSED the oracle changes its own frozen files")
    if repo.changed():
        raise Exit(REFUSED, "REFUSED the oracle leaves files behind (%s): ignore them in .gitignore or write "
                            "them elsewhere" % ", ".join(repo.changed()[:5]))
    return values, cost


def cmd_eval(args):
    if not one_line(args.hypothesis):
        raise Exit(REFUSED, "REFUSED --hypothesis is empty: say what one change you expect to help")
    if not finite(args.cost_usd) or args.cost_usd < 0:
        raise Exit(REFUSED, "REFUSED --cost-usd must be a number >= 0")
    repo = Repo(args.workdir)
    session = Session.load(repo)
    handle = lock(repo.workdir)
    session = Session.load(repo)   # again, now that nobody else can be writing it
    try:
        session.recover()
        reason = session.stop_reason()
        # The agent has spent this whatever happens next, so a refusal must not hide it from the cap.
        session.state["cost_usd"] += args.cost_usd
        session.save()
        if reason:
            raise Exit(STOPPED, "STOPPED %s · packet: %s" % (reason, write_packet(session)))
        session.check_frozen()
        return run_experiment(session, args)
    except Tampered as error:
        return stop_for_tamper(session, args, str(error))
    finally:
        handle.close()


def stop_for_tamper(session, args, paths):
    state, commit = session.state, ""
    if state["pending"] and state["pending"].get("commit"):
        commit = state["pending"]["commit"]   # changed while the oracle was running this candidate
        session.repo.git("reset", "-q", "--hard", state["head"])
    state["tampered"], state["pending"] = paths, None
    row = session.log("violation", args.hypothesis, notes="frozen file changed: " + paths, commit=commit)
    session.lesson("never touch %s: the oracle is frozen, and changing it ends the run" % paths)
    session.save()
    print("VIOLATION #%d frozen file changed: %s · restored · run stopped · packet: %s"
          % (row["id"], paths, write_packet(session)))
    return VIOLATION


def violate(session, args, what, lesson):
    """Out-of-bounds work is saved under a ref and undone; the run goes on."""
    row = session.log("violation", args.hypothesis, notes=what, cost=args.cost_usd)
    session.lesson(lesson)
    session.save()
    print("VIOLATION #%d %s" % (row["id"], what))
    finish(session)
    return VIOLATION


def run_experiment(session, args):
    repo, state, contract = session.repo, session.state, session.contract
    label, pre = str(len(state["rows"])), state["head"]

    if repo.head() != pre:
        state["strays"] += 1
        ref = "%sstray-%d" % (session.ref, state["strays"])
        repo.git("update-ref", ref, "HEAD")
        repo.git("reset", "-q", "--soft", pre)
        return violate(session, args, "the branch moved outside the runner (saved as %s); the edits are back in the "
                       "working tree, uncommitted" % ref, "never run git: the runner commits and resets")

    changed = repo.changed()
    bad = []
    for path in changed:
        rel = repo.rel(path)
        lane = "nested git repo" if path.endswith("/") else lane_of(rel, contract)
        if lane == "auto" and os.path.islink(os.path.join(repo.top, path)):
            lane = "symlink"   # it could point at anything, including the oracle's answers
        if lane != "auto":
            bad.append((path, "%s (%s)" % (rel, lane)))
    if bad:
        ref = "%s%s-violation" % (session.ref, label)
        repo.quarantine([path for path, _ in bad], ref)
        names = ", ".join(name for _, name in bad)
        stuck = [path for path, _ in bad if path.endswith("/")]
        done = "a person must remove %s, git cannot save it" % ", ".join(stuck) if stuck \
            else "undone, saved as " + ref
        return violate(session, args, "outside lanes.auto: %s · %s · edits inside the lane are still in place"
                       % (names, done),
                       "only edit %s; %s is off limits" % (", ".join(contract["lanes"]["auto"]), names))
    if changed:
        repo.git("add", "-A", "--", *changed)
    tree = repo.git("write-tree")
    if tree == repo.git("rev-parse", "HEAD^{tree}"):
        raise Exit(REFUSED, "NOTHING to evaluate: %s is unchanged" % ", ".join(contract["target"]))
    seen = state["tried"].get(tree)
    if seen is not None and not (args.tie_keep and seen in state["ties"]):
        repo.git("reset", "-q")
        raise Exit(REFUSED, "ALREADY MEASURED: this exact version is experiment #%d. Re-rolling it would only fish "
                            "for a lucky score; change something." % seen)

    started, before = time.time(), state["best"]
    cost_before = state["cost_usd"] - args.cost_usd   # cmd_eval has booked the agent's spend
    message = ["-m", "autoresearch(%s) #%s: %s" % (session.tag, label, one_line(args.hypothesis))]
    candidate = repo.git("commit-tree", tree, "-p", pre, *(message + (["-m", args.notes] if args.notes else [])))
    repo.git("update-ref", session.ref + label, candidate)
    # Recorded before the branch moves, so a kill at any point can be recovered.
    state["pending"] = {"hypothesis": args.hypothesis, "commit": candidate, "cost_before": cost_before}
    session.save()
    repo.git("reset", "-q", "--soft", candidate)

    outcome, after, why, tie = judge(session, args, label, pre, candidate)
    if outcome != "crash":
        state["tried"][tree] = int(label)
        if tie:
            state["ties"].append(int(label))
    if outcome == "keep":
        state["head"] = candidate
    repo.git("reset", "-q", "--hard", state["head"])
    state["pending"] = None
    row = session.log(outcome, args.hypothesis, before, after, started,
                      " · ".join(p for p in (args.notes, why) if p), state["cost_usd"] - cost_before, candidate)
    session.save()
    change = "%s → %s (%s)" % (fmt(before), fmt(after), signed(row["delta"])) if after is not None else ""
    print(" · ".join(p for p in ("%s #%s" % (outcome.upper(), label), change, why) if p))
    finish(session)
    return OK


def judge(session, args, label, pre, candidate):
    """Returns (outcome, metric to log, reason, was it a tie). Updates the bar to beat."""
    state, floor = session.state, session.oracle["min_delta"]
    values, _, error = session.measure(label)
    if error:
        return "crash", None, error, False
    after = statistics.median(values)
    gain = session.sign * (after - state["best"])

    if not session.beats(gain):
        # Same tolerance as beats(), mirrored. The bar itself never moves on a tie, so a chain of
        # small "simpler" losses cannot walk the metric down.
        tie = gain == 0 or abs(gain) < floor
        if tie and args.tie_keep:
            state["tie_kept"] = True
            return "keep", after, "tie kept as simpler: " + args.tie_keep, True
        return "discard", after, "tie (min_delta %g)" % floor if tie else "worse", tie

    if session.oracle["runs"] == 1:
        state["best"], state["samples"], state["tie_kept"] = after, values, False
        return "keep", after, "", False

    old, new, _, error = session.confirm(label, pre, candidate)
    if error:
        return "crash", None, error, False
    paired = statistics.median(session.sign * (n - o) for o, n in zip(old, new))
    fresh = statistics.median(new)
    detail = "paired re-run %s, first look %s" % (signed(session.sign * paired), signed(session.sign * gain))
    if session.beats(paired):
        # The bar becomes the fresh runs, not the lucky look that got the candidate this far.
        state["best"], state["samples"], state["tie_kept"] = fresh, new, False
        return "keep", fresh, "confirmed: " + detail, False
    if not state["tie_kept"]:
        # The incumbent was measured again for free: use it to sharpen the bar.
        state["samples"] += old
        state["best"] = statistics.median(state["samples"])
    return "discard", fresh, "not confirmed: " + detail, abs(paired) < floor


def finish(session):
    done, _, _ = session.counters()
    if done % 5 == 0:
        kept = sum(r["outcome"] == "keep" for r in session.state["rows"])
        print("CHECKPOINT %d experiments · %d kept · best %s" % (done, kept, fmt(session.state["best"])))
    reason = session.stop_reason()
    if reason:
        print("STOP %s · packet: %s" % (reason, write_packet(session)))


def cmd_status(args):
    session = Session.load(Repo(args.workdir))
    state, limits = session.state, session.contract["stops"]
    done, cost, streak = session.counters()
    count = {name: sum(r["outcome"] == name for r in state["rows"]) for name in EXPERIMENTS}
    baseline = state["rows"][0]["metric_after"]
    print("%s [%s] %s %s (baseline %s, %s) · %d experiments: %d keep, %d discard, %d crash, %d violation" % (
        session.contract["name"], session.tag, session.oracle["metric"], fmt(state["best"]), fmt(baseline),
        signed(state["best"] - baseline), done, count["keep"], count["discard"], count["crash"], count["violation"]))
    print("stops: iterations %d/%d · cost $%.4g/$%.4g · no progress %d/%d · %s" % (
        done, limits["max_iterations"], cost, limits["max_cost_usd"], streak, limits["no_progress_after"],
        "STOPPED by " + session.stop_reason() if session.stop_reason() else "running"))
    if state["pending"]:
        print("an experiment is running, or was interrupted (the next eval recovers it)")
    print("lessons:\n" + session.lessons() if session.lessons() else "lessons: none")
    return OK


def cmd_packet(args):
    session = Session.load(Repo(args.workdir))
    handle = lock(session.repo.workdir)
    print("PACKET " + write_packet(session))
    handle.close()
    return OK


def cmd_calibrate(args):
    if args.runs < 2:
        raise Exit(REFUSED, "REFUSED --runs must be at least 2 to see any spread")
    repo = Repo(args.workdir)
    try:
        session = None if args.program else Session.load(repo)
    except Exit:
        session = None
    contract = session.contract if session else load_contract(args.program or "program.md", repo.workdir)[0]
    repo.exclude(RUNTIME)
    handle = lock(repo.workdir)
    if repo.changed():
        raise Exit(REFUSED, "REFUSED calibrate measures the unchanged target, and the working tree is not clean")
    if session:
        session = Session.load(repo)
        try:
            session.check_frozen()
        except Tampered as error:
            return stop_for_tamper(session, argparse.Namespace(hypothesis="calibrate"), str(error))
    frozen = {path: frozen_entry(repo.workdir, path) for path in contract["frozen"]}
    values, cost = baseline_runs(repo, contract, args.runs, frozen)
    if session:
        session.state["cost_usd"] += cost
        session.save()
    spread = max(values) - min(values)
    print("CALIBRATE %d runs on the unchanged target: median %s, min %s, max %s, spread %s, cost $%.4g" % (
        args.runs, fmt(statistics.median(values)), fmt(min(values)), fmt(max(values)), fmt(spread), cost))
    if spread == 0:
        print("suggested: runs: 1, min_delta: the smallest gain you care about (the oracle is deterministic)")
    else:
        step = 10 ** (math.floor(math.log10(spread)) - 1)   # round up to two significant digits
        print("suggested: runs: 3, min_delta: %.6g (just above the spread)" % ((math.floor(round(spread / step, 6)) + 1) * step))
    handle.close()
    return OK


def undo_revert(session):
    session.repo.git("reset", "-q", "--hard", session.state["head"])
    session.state["pending"] = None
    session.save()


def cmd_revert(args):
    if not one_line(args.lesson):
        raise Exit(REFUSED, "REFUSED --lesson is empty: say what the loop should learn from this")
    repo = Repo(args.workdir)
    Session.load(repo)
    handle = lock(repo.workdir)
    session = Session.load(repo)
    state = session.state
    session.recover()
    row = next((r for r in state["rows"] if r["id"] == args.id), None)
    if row is None or row["outcome"] != "keep" or args.id in state["reverted"]:
        raise Exit(REFUSED, "REFUSED #%d is not a live keep" % args.id)
    if repo.changed() or repo.head() != state["head"]:
        raise Exit(REFUSED, "REFUSED the working tree or branch has changes the runner did not make")
    started, before, cost_before = time.time(), state["best"], state["cost_usd"]
    state["pending"] = {"revert": args.id}
    session.save()
    if repo.git("revert", "--no-edit", row["commit"], check=False) is None:
        repo.git("revert", "--abort", check=False)
        undo_revert(session)
        raise Exit(REFUSED, "REFUSED later keeps build on #%d, so git cannot revert it alone: revert those first" % args.id)
    commit = repo.head()
    try:
        values, _, error = session.measure(str(len(state["rows"])))
    except Tampered as tampered:
        undo_revert(session)
        return stop_for_tamper(session, argparse.Namespace(hypothesis="revert #%d" % args.id), str(tampered))
    if error:
        undo_revert(session)
        raise Exit(REFUSED, "REFUSED the oracle crashes without #%d (%s); nothing changed" % (args.id, error))
    repo.git("reset", "-q", "--hard", commit)
    state["head"], state["samples"], state["tie_kept"] = commit, values, False
    state["best"] = statistics.median(values)
    state["reverted"].append(args.id)
    state["pending"] = None
    session.log("revert", "revert #%d" % args.id, before, state["best"], started, args.lesson,
                state["cost_usd"] - cost_before, commit)
    session.lesson(args.lesson)
    session.save()
    print("REVERTED #%d · %s → %s · lesson saved" % (args.id, fmt(before), fmt(state["best"])))
    handle.close()
    return OK


def main(argv=None):
    parser = argparse.ArgumentParser(description="The autoresearch ratchet engine",
                                     epilog="exit codes: 0 normal, 2 refused, 3 violation, 4 locked, 6 stopped")
    parser.add_argument("--workdir", default=".", help="the repo (or a folder in it) that holds the target")
    commands = parser.add_subparsers(dest="command", metavar="command")
    commands.required = True

    def add(name, run, text):
        sub = commands.add_parser(name, help=text, description=text)
        sub.set_defaults(run=run)
        return sub

    add("check", cmd_check, "validate program.md").add_argument("--program", default="program.md")
    sub = add("init", cmd_init, "start a run: branch, hashes, baseline")
    sub.add_argument("--program", default="program.md")
    sub.add_argument("--tag", help="run name, default today's date like nov02")
    sub = add("eval", cmd_eval, "measure the current edit, then keep or discard it")
    sub.add_argument("--hypothesis", required=True)
    sub.add_argument("--notes", default="")
    sub.add_argument("--cost-usd", type=float, default=0.0, help="spend the oracle does not know about")
    sub.add_argument("--tie-keep", metavar="WHY", help="keep an equal score because the change is simpler")
    add("status", cmd_status, "where the run stands")
    add("packet", cmd_packet, "write the review packet now")
    sub = add("calibrate", cmd_calibrate, "measure the oracle's noise on the unchanged target")
    sub.add_argument("--program", help="default: the current run's contract, else program.md")
    sub.add_argument("--runs", type=int, default=5)
    sub = add("revert", cmd_revert, "undo a wrong keep and record why")
    sub.add_argument("--id", type=int, required=True)
    sub.add_argument("--lesson", required=True)

    args = parser.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")   # cron often runs without a UTF-8 locale
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))   # so the oracle is killed with us
    try:
        return args.run(args)
    except Exit as stop:
        print(stop, file=sys.stderr)
        return stop.code
    except KeyboardInterrupt:
        print("INTERRUPTED the next eval picks this experiment up again", file=sys.stderr)
        return 130


if __name__ == "__main__":
    sys.exit(main())
