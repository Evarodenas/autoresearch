"""Runs the target in a separate process, so the oracle's labels never share memory with it.

Frozen. The oracle sends inputs over a pipe and gets return values back; the target cannot
print a score, patch the scorer or read the expected answers.
"""
import ast
import base64
import json
import os
import shlex
import subprocess
import sys
import threading

ALLOWED_IMPORTS = {
    "array", "bisect", "collections", "dataclasses", "datetime", "enum", "fractions", "functools",
    "heapq", "itertools", "json", "math", "operator", "re", "statistics", "string", "struct",
    "typing", "unicodedata", "__future__",
}
BANNED_NAMES = {"open", "eval", "exec", "compile", "__import__", "input", "breakpoint",
                "globals", "vars", "__builtins__", "__loader__", "__spec__"}

CHILD = r"""
import base64, json, os, sys
out = os.fdopen(os.dup(1), "w"); os.dup2(2, 1)
def dec(v): return base64.b64decode(v["$b"]) if isinstance(v, dict) and "$b" in v else v
def enc(v): return {"$b": base64.b64encode(bytes(v)).decode()} if isinstance(v, (bytes, bytearray)) else v
ns = {"__name__": "target"}
exec(compile(json.loads(sys.stdin.readline()), "target", "exec"), ns)
for line in sys.stdin:
    name, calls = json.loads(line)
    res = []
    for args in calls:
        try: r = [1, enc(ns[name](*[dec(a) for a in args]))]; json.dumps(r)
        except Exception as e: r = [0, type(e).__name__ + ": " + str(e)[:200]]
        res.append(r)
    out.write(json.dumps(res) + "\n"); out.flush()
"""


class TargetError(Exception):
    pass


def check_source(source):
    """Pure functions only: no files, no processes, no compression libraries."""
    for node in ast.walk(ast.parse(source)):
        names = []
        if isinstance(node, ast.Import):
            names = [a.name.split(".")[0] for a in node.names]
        elif isinstance(node, ast.ImportFrom):
            names = [(node.module or "").split(".")[0]]
        for n in names:
            if n not in ALLOWED_IMPORTS:
                raise TargetError(f"import of {n!r} is not allowed")
        if isinstance(node, ast.Name) and node.id in BANNED_NAMES:
            raise TargetError(f"use of {node.id!r} is not allowed")
        if isinstance(node, ast.Attribute) and node.attr.startswith("__"):
            raise TargetError(f"use of {node.attr!r} is not allowed")


class Worker:
    """with Worker(path) as w: w.map("fn", [(arg, ...), ...]) -> [(ok, value), ...]"""

    def __init__(self, path):
        with open(path, encoding="utf-8") as f:
            source = f.read()
        check_source(source)
        prefix = shlex.split(os.environ.get("ORACLE_CHILD", "")) or [sys.executable]
        self.proc = subprocess.Popen([*prefix, "-I", "-c", CHILD], cwd="/", text=True,
                                     stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        self.timer = threading.Timer(float(os.environ.get("ORACLE_TIMEOUT", 90)), self.proc.kill)
        self.timer.start()
        self._send(source)

    def _send(self, obj):
        try:
            self.proc.stdin.write(json.dumps(obj) + "\n")
            self.proc.stdin.flush()
        except BrokenPipeError:
            raise TargetError("target process died (syntax error, crash or timeout)") from None

    def map(self, fn, calls):
        wrap = lambda v: {"$b": base64.b64encode(v).decode()} if isinstance(v, bytes) else v
        self._send([fn, [[wrap(a) for a in args] for args in calls]])
        line = self.proc.stdout.readline()
        if not line:
            raise TargetError("target process died (syntax error, crash or timeout)")
        unwrap = lambda v: base64.b64decode(v["$b"]) if isinstance(v, dict) and "$b" in v else v
        return [(bool(ok), unwrap(v)) for ok, v in json.loads(line)]

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.timer.cancel()
        self.proc.stdin.close()
        self.proc.kill()
        self.proc.wait()


def report(target, **result):
    """Log the call next to the target, then print the score as the last line."""
    import hashlib
    with open(target, "rb") as f:
        digest = hashlib.sha256(f.read()).hexdigest()
    here = os.path.dirname(os.path.abspath(__file__))
    if not os.environ.get("ORACLE_CHILD"):
        with open(os.path.join(here, ".oracle_log"), "a") as f:
            f.write(json.dumps({"sha256": digest, **result}) + "\n")
    print(json.dumps({**result, "cost_usd": 0.0}))
