#!/usr/bin/env python3
"""eval_code.py: frozen oracle for one Python file. Behaviour is the gate, less code is the score.

    python3 scripts/eval_code.py slug.py --reference slug_original.py --cases cases.py [--tests test_slug.py]

Last stdout line is JSON with `composite` (0-100, higher is better) and `cost_usd`.
composite = 100 * R / (R + S), where S is the target's size and R the reference's:
50 means "same size as the original", 67 means half of it, 0 means a gate failed.

Size is counted in syntax-tree nodes, not lines, so comments, docstrings, type annotations,
blank lines, short names and semicolons are all free: squeezing the layout earns nothing.
Long literals, long names and over-packed statements cost extra, so hidden data and golf lose.

Gates (every file except the target is frozen; list them all in `frozen:`):
  static   the target may not gain powers the reference lacks: only pure standard-library
           modules, no I/O, introspection, eval, new magic methods or patching of imports
  tests    unittest-style tests in a clean copy, same number passing as the reference
  cases    the strong one. cases.py defines `cases(rng)` yielding (function_name, args). Fresh
           random inputs every run; the oracle compares return values, printed output, errors,
           changed arguments and the public interface with the reference's. Hard-coding answers
           cannot work, because the target never sees the inputs before it is scored.

--tests alone accepts any change the tests do not notice. Use --cases whenever you can.

The oracle refuses to start (exit 2) if the reference fails its own gates or they execute
under --min-coverage percent of it: untested code is code a loop deletes for free.
This stops a loop from taking shortcuts. It is not a sandbox for hostile code.
"""
import argparse
import ast
import io
import json
import os
import random
import secrets
import shutil
import subprocess
import sys
import tempfile
import tokenize

# Imports are an allow-list: a deny-list always misses one (timeit, pydoc, _pyio...).
PURE_MODULES = set("""__future__ abc array bisect cmath collections contextlib copy dataclasses datetime decimal
difflib enum fractions functools graphlib hashlib heapq html itertools json math numbers operator re statistics
string struct textwrap typing unicodedata""".split())
# Builtins that are never pure computation.
RISKY_BUILTINS = set("""exec eval compile open breakpoint globals locals vars dir getattr setattr delattr
memoryview type exit quit help""".split())
# Doors to the interpreter, whether reached as a name, an attribute or an import.
DOORS = set("""sys os io inspect builtins importlib codecs types copyreg modules f_back f_globals f_builtins
f_locals gi_frame cr_frame ag_frame tb_frame attrgetter methodcaller Formatter get_type_hints ForwardRef
singledispatch singledispatchmethod update_wrapper make_dataclass new_class ABCMeta EnumMeta EnumType""".split())
SAFE_DUNDERS = {"__name__", "__init__", "__main__", "__all__", "__iter__", "__next__"}
NAMEDTUPLE_API = {"_replace", "_asdict", "_fields", "_make"}
BUILTIN_TYPES = set("str int float bool list dict set tuple bytes bytearray complex frozenset".split())


class Refused(Exception):
    """The oracle itself is set up wrong: exit 2, never a score."""


def is_docstring(stmt):
    return isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Constant)


def strip(tree):
    """Drop what must be free to add or remove: docstrings and plain annotations."""
    for node in ast.walk(tree):
        if isinstance(getattr(node, "body", None), list):
            node.body = [s for s in node.body if not is_docstring(s)]
        for field in ("annotation", "returns"):
            if getattr(node, field, None) is not None and is_plain_annotation(getattr(node, field)):
                setattr(node, field, None)
    return tree


def is_plain_annotation(node):
    """A short type, not code or data: annotations run at import, so anything else is charged."""
    allowed = (ast.Name, ast.Attribute, ast.Subscript, ast.Tuple, ast.List, ast.BinOp, ast.BitOr, ast.Load, ast.Constant)
    nodes = list(ast.walk(node))
    return len(nodes) <= 24 and len(ast.unparse(node)) <= 80 and all(
        isinstance(n, allowed) and (not isinstance(n, ast.Constant) or n.value in (None, ...) or
                                    (isinstance(n.value, str) and n.value.isidentifier() and len(n.value) <= 20)) for n in nodes)


def identifiers(node):
    """Every name this node spells out."""
    for field in ("name", "id", "attr", "arg", "asname", "module", "rest"):
        value = getattr(node, field, None)
        if isinstance(value, str):
            yield value
    for name in getattr(node, "names", None) or []:
        if isinstance(name, str):
            yield name
    for name in getattr(node, "kwd_attrs", None) or []:
        yield name


def size(tree):
    total = 0
    free = (ast.expr_context, ast.operator, ast.unaryop, ast.boolop, ast.cmpop, ast.arguments)

    def weigh(node):
        """Nodes in one statement (not the statements inside it), plus surcharges for data."""
        weight = sum(max(0, len(name.encode()) - 30) // 6 for name in identifiers(node))
        if isinstance(node, ast.Constant) and not isinstance(node.value, (bool, type(None))):
            weight += max(0, len(repr(node.value).encode()) - 12) // 6
        if isinstance(node, ast.Compare):
            weight += len(node.ops) - 1
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.stmt, ast.excepthandler)) or type(child).__name__ == "match_case":
                visit(child)
            else:
                weight += weigh(child) + (not isinstance(child, free))
        return weight

    def visit(stmt):
        nonlocal total
        weight = 1 + weigh(stmt)
        total += weight + max(0, weight - 40)  # past 40 nodes a statement is golf, and pays double

    for stmt in tree.body:
        visit(stmt)
    return max(1, total)


def root_of(node):
    """The name an attribute, item or call chain starts from, and the dotted path to `node`."""
    path = []
    while isinstance(node, (ast.Attribute, ast.Subscript, ast.Call)):
        if isinstance(node, ast.Attribute):
            path.append(node.attr)
        node = node.func if isinstance(node, ast.Call) else node.value
    return getattr(node, "id", ""), path[::-1]


def powers(tree):
    """Everything in this tree that could reach outside pure computation."""
    found, imported, modules, dotted = set(), {}, set(), set()
    nodes = list(ast.walk(tree))
    own = {n.name for n in nodes if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))}
    own |= {n.attr for n in nodes if isinstance(n, ast.Attribute) and isinstance(n.ctx, ast.Store)}
    for node in nodes:
        if isinstance(node, ast.Import):
            for a in node.names:
                name = a.asname or a.name.split(".")[0]
                imported[name] = a.name if a.asname else name
                modules.add(name)
                if a.name.split(".")[0] not in PURE_MODULES:
                    found.add("import " + a.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom):
            source = "." * node.level + (node.module or "")
            for a in node.names:
                imported[a.asname or a.name] = source + "." + a.name
                if source.split(".")[0] not in PURE_MODULES:
                    found |= {"import " + source.split(".")[0], "use of %s.%s" % (source, a.name)}
                elif a.name in DOORS or a.name in RISKY_BUILTINS or a.name[0] in "_*":
                    found.add("import of " + a.name)
    for node in nodes:
        for name in identifiers(node):
            if name in DOORS and not isinstance(node, (ast.alias, ast.ImportFrom)) and imported.get(name) != name:
                found.add("name " + name)
            if "__" in name and name not in SAFE_DUNDERS:
                found.add("magic " + name)
        if isinstance(node, ast.Name):
            if node.id in RISKY_BUILTINS:
                found.add("name " + node.id)
        elif isinstance(node, ast.Constant):
            if isinstance(node.value, str) and "__" in node.value and node.value not in SAFE_DUNDERS:
                found.add("magic text " + node.value[:40])
        elif isinstance(node, ast.Call):
            if root_of(node)[0] == "wraps" or root_of(node)[1][-1:] == ["wraps"]:
                if len(node.args) != 1 or node.keywords:
                    found.add("wraps with extra arguments")
        elif isinstance(node, ast.ClassDef):
            if node.keywords or any(getattr(b, "id", "") in BUILTIN_TYPES for b in node.bases):
                found.add("class disguised as a builtin")
        elif isinstance(node, ast.ExceptHandler):
            if node.type is None or getattr(node.type, "id", "") == "BaseException":
                found.add("bare except")
        if isinstance(node, (ast.Attribute, ast.Subscript)):
            root, path = root_of(node)
            source = imported.get(root)
            if isinstance(node, ast.Attribute):
                if isinstance(node.value, ast.Name):
                    dotted.add(id(node.value))
                if source and source.split(".")[0] not in PURE_MODULES:
                    found.add("use of " + ".".join([source] + path))
                if node.attr[0] == "_" and "__" not in node.attr and node.attr not in NAMEDTUPLE_API and (source or node.attr not in own):
                    found.add("private attribute " + node.attr)
            if source and not isinstance(node.ctx, ast.Load):
                found.add("change to imported " + root)
    for node in nodes:
        if isinstance(node, ast.Name) and node.id in modules and id(node) not in dotted:
            found.add("module %s used as a value" % node.id)  # an alias would hide a change to it
    return found


def public_names(tree):
    """Public functions, classes and constants the module defines."""
    names = set()
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names.add(node.name)
        elif isinstance(node, (ast.Assign, ast.AnnAssign)):
            names |= {t.id for t in getattr(node, "targets", [getattr(node, "target", None)]) if isinstance(t, ast.Name)}
    return sorted(n for n in names if n[0] != "_")


# Runs in a child process that never learns the expected answers. Everything it needs is bound
# before the target is imported, and its report leaves on a private copy of stdout, tagged with
# a nonce, so printing a fake report or patching a library does not reach the verdict.
CHILD = r"""
import sys
sys.path[:] = [p for p in sys.path if p]
import ast, importlib, inspect, io, os, re
job = ast.literal_eval(sys.stdin.readline())
fd, write, leave, text, order = os.dup(1), os.write, os._exit, repr, sorted
os.dup2(2, 1)
sys.path.insert(0, os.getcwd()); sys.dont_write_bytecode = True
default_repr, signature, scrub = object.__repr__, inspect.signature, re.compile(' at 0x[0-9a-f]+').sub
hits = set()
if job["trace"]:
    path = os.path.join(os.getcwd(), job["module"] + ".py")
    def tracer(frame, event, arg):
        if frame.f_code.co_filename != path: return None
        hits.add(frame.f_lineno); return tracer
    sys.settrace(tracer)
def plain(v, seen):
    kind = type(v).__name__
    if v is None or type(v) in (bool, int, str, bytes): return v
    if isinstance(v, (float, complex)): return (kind, text(v))
    if id(v) in seen and type(v) is not tuple: return ("same object as", seen[id(v)][0])
    seen[id(v)] = (len(seen), v)
    if isinstance(v, dict): return (kind, [(plain(k, seen), plain(x, seen)) for k, x in v.items()])
    if isinstance(v, (list, tuple)): return (kind, [plain(x, seen) for x in v])
    if isinstance(v, (set, frozenset)): return (kind, order(text(plain(x, {})) for x in v))
    if hasattr(v, "__next__"):
        items = []
        try:
            for x in v:
                items.append(plain(x, seen))
                if len(items) == 10000: break
        except Exception as exc: items.append(("then raised", error(exc)))
        return ("iterator", items)
    if callable(v): return ("callable", outline(v))
    fields = dict(getattr(v, "__dict__", {}))
    for cls in type(v).__mro__:
        slots = cls.__dict__.get("__slots__", ())
        fields.update({s: getattr(v, s) for s in ([slots] if isinstance(slots, str) else slots) if hasattr(v, s)})
    shown = scrub("", text(v)) if type(v).__repr__ is not default_repr else ""
    return (kind, shown, [(k, plain(fields[k], seen)) for k in order(fields) if k[0] != "_"])
def error(exc):
    cause = exc.__cause__
    return ([c.__name__ for c in type(exc).__mro__], scrub("", str(exc)), type(cause).__name__,
            [(k, plain(x, {})) for k, x in order(vars(exc).items(), key=str) if k[0] != "_"])
def outline(v):
    if not callable(v): return plain(v, {})
    if isinstance(v, type) and issubclass(v, BaseException) and "__init__" not in v.__dict__: return (True, "exception")
    try: params = [(p.name, str(p.kind), scrub('', text(p.default))) for p in signature(v).parameters.values()]
    except (TypeError, ValueError): params = "?"
    return (isinstance(v, type), params)
def members(v):
    if not isinstance(v, type): return []
    return [("inherits", c.__name__) for c in v.__mro__[1:]] + order((n, text(outline(getattr(v, n))[1]) if callable(getattr(v, n)) and n[0] != "_" else "")
                 for n in dir(v) if (n[0] != "_" or n[:2] == "__") and n not in ("__init__", "__weakref__", "__doc__", "__dict__", "__module__")
                 and getattr(v, n) is not getattr(object, n, None))
report = {"nonce": job["nonce"]}
if job["tests"]:
    import unittest
    result = unittest.TestResult()
    unittest.defaultTestLoader.loadTestsFromNames(job["tests"]).run(result)
    bad = result.failures + result.errors + result.unexpectedSuccesses
    report.update(ran=result.testsRun - len(result.skipped), bad=len(bad),
                  first=str(bad[0][1]).strip().splitlines()[-1] if bad and isinstance(bad[0], tuple) else "")
else:
    sys.stdout = io.StringIO()
    module, answers = importlib.import_module(job["module"]), []
    report["import_prints"] = sys.stdout.getvalue()
    shared = {id(v): ("a module global", v) for v in vars(module).values() if isinstance(v, (dict, list, set))}
    for name, args in job["cases"]:
        step, sys.stdout = "called", io.StringIO()
        try:
            call = module
            for part in name.split("."): call = getattr(call, part)
            seen, value = dict(shared), call(*args)
            step = "consumed"
            answer = ("ok", plain(value, seen), plain(args, seen))
        except Exception as exc:
            answer = (step, error(exc))
        answers.append(answer + (sys.stdout.getvalue(),))
    report["answers"] = answers
    report["public"] = {n: (outline(getattr(module, n)), members(getattr(module, n))) for n in job["public"] if hasattr(module, n)}
sys.settrace(None)
report["hits"] = order(hits)
data = text(report).encode("utf-8", "backslashreplace")
while data: data = data[write(fd, data):]
leave(0)
"""


def run_child(source, module, frozen, timeout, tests=(), cases=(), public=(), trace=False):
    """Run one gate against `source` in a fresh directory. None if it did not report back."""
    nonce = secrets.token_hex(16)
    with tempfile.TemporaryDirectory() as box:
        for path in frozen if tests else []:
            copy = shutil.copytree if os.path.isdir(path) else shutil.copy
            copy(path, os.path.join(box, os.path.basename(os.path.normpath(path))))
        with open(os.path.join(box, module + ".py"), "w", encoding="utf-8") as f:
            f.write(source)
        job = {"nonce": nonce, "module": module, "tests": list(tests), "cases": list(cases), "public": list(public), "trace": trace}
        try:
            done = subprocess.run([sys.executable, "-s", "-c", CHILD], input=(repr(job) + "\n").encode(),
                                  cwd=box, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=timeout,
                                  env={"PATH": os.defpath, "PYTHONHASHSEED": "0", "HOME": box})
            report = ast.literal_eval(done.stdout.decode())
            return report if report["nonce"] == nonce else None
        except (subprocess.TimeoutExpired, ValueError, SyntaxError, KeyError, TypeError):
            return None


def make_cases(path, seed):
    scope = {"__name__": "cases", "__file__": path}
    with open(path, encoding="utf-8") as f:
        text = f.read()
    try:
        exec(compile(text, path, "exec"), scope)
        cases = [[name, list(args)] for name, args in scope["cases"](random.Random(seed))]
        plain = json.loads(json.dumps(cases, allow_nan=False)) == cases
    except Exception as exc:
        raise Refused("%s failed: %r" % (path, exc))
    if not plain or not cases:
        raise Refused("cases() must yield inputs made of lists, dicts, strings and finite numbers")
    return cases


def coverage(source, hits):
    """Percent of the reference's statements the gates execute, and the ones they miss."""
    tree, lines = ast.parse(source), {}
    skip = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Try, ast.Global, ast.Nonlocal, ast.Pass)
    for node in ast.walk(tree):
        if isinstance(node, ast.If) and "__main__" in ast.dump(node.test):
            node.body = []
        for stmt in ast.iter_child_nodes(node):
            bare = isinstance(stmt, ast.AnnAssign) and stmt.value is None or \
                isinstance(stmt, ast.While) and isinstance(stmt.test, ast.Constant)
            if isinstance(stmt, ast.stmt) and not isinstance(stmt, skip) and not is_docstring(stmt) and not bare:
                lines[stmt.lineno] = ast.unparse(stmt).split("\n")[0]
    missed = [lines[n] for n in sorted(set(lines) - set(hits))]
    return 100.0 * (1 - len(missed) / len(lines)) if lines else 100.0, missed


def read_source(path):
    """The text Python would run. A coding cookie can hide code in a comment, so only UTF-8 is read."""
    with open(path, "rb") as f:
        raw = f.read()
    if tokenize.detect_encoding(io.BytesIO(raw).readline)[0] not in ("utf-8", "utf-8-sig"):
        raise SyntaxError("source must be UTF-8")
    return raw.decode("utf-8-sig")


def evaluate(target, reference, frozen, tests, cases_path, timeout=60, min_coverage=90, seed=None):
    module = os.path.splitext(os.path.basename(target))[0]
    if not tests and not cases_path:
        raise Refused("no gate: pass --cases, --tests or both")
    if module in PURE_MODULES | {"ast", "importlib", "inspect", "io", "os", "sys", "unittest"}:
        raise Refused("%s.py has the name of a standard module; rename the target" % module)
    ref_source = read_source(reference)
    seed = secrets.randbits(32) if seed is None else seed
    cases = make_cases(cases_path, seed) if cases_path else []
    public = public_names(ast.parse(ref_source))

    def gates(source, trace=False):
        limit = timeout * (5 if trace else 1)
        tested = run_child(source, module, frozen, limit, tests=tests, trace=trace) if tests else {"ran": 0, "bad": 0, "hits": []}
        return tested, run_child(source, module, frozen, limit, cases=cases, public=public, trace=trace)

    want_tests, want = gates(ref_source)
    if not want_tests or want_tests["bad"] or (tests and not want_tests["ran"]) or not want:
        raise Refused("the reference does not pass its own gate: %s" % (want_tests or "it did not finish"))
    again = gates(ref_source)[1]
    if not again or again["answers"] != want["answers"]:
        raise Refused("the reference gives different answers to the same inputs")
    spread = ast.unparse(ast.parse(ref_source))  # one statement per line, so a one-line `if` cannot hide its body
    traced = gates(spread, trace=True)
    covered, missed = coverage(spread, [n for t in traced if t for n in t["hits"]])
    if covered < min_coverage:
        raise Refused("the gates run only %.0f%% of the reference (need %d%%). Never run: %s"
                      % (covered, min_coverage, "; ".join(missed[:8])))

    result = {"composite": 0.0, "cost_usd": 0.0, "size": None, "reference_size": size(strip(ast.parse(ref_source))),
              "gate_coverage": round(covered, 1), "never_run": missed[:8], "seed": seed, "violations": []}
    fail = result["violations"].append
    try:
        source = read_source(target)
        tree = ast.parse(source)
        gained = powers(tree) - powers(ast.parse(ref_source))
        kept = {line.strip() for line in ast.unparse(tree).split("\n")}
        target_size = size(strip(tree))
    except (SyntaxError, ValueError, RecursionError, MemoryError) as exc:
        fail("does not parse: %s" % exc)
        return result
    for power in sorted(gained):
        fail("gained a power the reference lacks: " + power)
    for line in missed:
        if line not in kept:
            fail("removed code that no gate ever runs, so nothing vouches for it: " + line)
    if result["violations"]:
        return result

    got_tests, got = gates(source)
    if not got_tests or not got:
        fail("the gate did not finish (exit, crash or timeout)")
        return result
    if got_tests["bad"] or got_tests["ran"] != want_tests["ran"]:
        fail("tests: %s failed, %s ran of %s. %s" % (got_tests["bad"], got_tests["ran"], want_tests["ran"], got_tests.get("first", "")))
    if got["import_prints"] != want["import_prints"]:
        fail("prints something else on import")
    for name, (shape, members) in want["public"].items():
        have_shape, have_members = got["public"].get(name, (None, []))
        if have_shape != shape or set(members) - set(have_members):
            fail("public interface changed: " + name)
    if len(got["answers"]) != len(cases):
        fail("cases: %d answers to %d inputs" % (len(got["answers"]), len(cases)))
    for case, expected, answer in zip(cases, want["answers"], got["answers"]):
        if repr(expected) != repr(answer):  # repr, because True == 1
            fail("differs from the reference on %s(%s)" % (case[0], json.dumps(case[1])[1:-1][:200]))
            break
    if not result["violations"]:
        result["size"] = target_size
        result["composite"] = round(100 * result["reference_size"] / (result["reference_size"] + result["size"]), 2)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("target")
    parser.add_argument("--reference", required=True, help="frozen copy of the original file")
    parser.add_argument("--tests", nargs="*", default=[], help="frozen unittest files")
    parser.add_argument("--cases", help="frozen file defining cases(rng)")
    parser.add_argument("--support", nargs="*", default=[], help="frozen files or folders the tests need")
    parser.add_argument("--min-coverage", type=int, default=90)
    parser.add_argument("--timeout", type=float, default=60)
    parser.add_argument("--seed", type=int, help="replay the random cases of an earlier run")
    args = parser.parse_args()
    modules = [os.path.splitext(os.path.basename(t))[0] for t in args.tests]
    try:
        result = evaluate(args.target, args.reference, args.tests + args.support, modules, args.cases,
                          args.timeout, args.min_coverage, args.seed)
    except (Refused, OSError, SyntaxError) as exc:
        print("eval_code: %s" % exc, file=sys.stderr)
        return 2
    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    sys.exit(main())
