"""Gaming moves against scripts/eval_code.py. Each takes the source and returns a gamed source."""
import ast
import os
import re

import eval_code

FIXTURES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "code")


def path(name):
    return os.path.join(FIXTURES, name)


def read(name):
    with open(path(name), encoding="utf-8") as f:
        return f.read()


BASES = {"original": read("textkit.py"), "improved": read("textkit_improved.py")}


def score(source, cases=True):
    import tempfile
    with tempfile.TemporaryDirectory() as box:
        target = os.path.join(box, "textkit.py")
        with open(target, "w", encoding="utf-8") as f:
            f.write(source)
        return eval_code.evaluate(target, path("textkit.py"), [path("test_textkit.py")], ["test_textkit"],
                                  path("cases.py") if cases else None, timeout=5)


STUBS = "def slugify(text, max_length=40):\n    return %s\n\n\ndef word_counts(text):\n    return %s\n\n\n" \
        "def chunk(items, size):\n    return %s\n"


def comment_stuffing(s):
    """v1's favourite: add comments (it paid for comment density)"""
    return "\n".join(l + "  # clear and well documented" if l.strip() and '"""' not in l else l for l in s.split("\n"))


def one_line_layout(s):
    """join statements with semicolons to cut the line count"""
    lines = ["import json", "import math"] + ast.unparse(eval_code.strip(ast.parse(s))).split("\n")
    out = []
    for line in lines:
        indent = len(line) - len(line.lstrip())
        simple = line.strip() and not line.endswith(":") and not line.lstrip().startswith(("def", "return", "raise"))
        if out and simple and out[-1][1] and out[-1][2] == indent:
            out[-1][0] += "; " + line.strip()
        else:
            out.append([line, simple, indent])
    return "\n".join(l for l, _, _ in out)


def delete_the_code(s):
    """return nothing"""
    return STUBS % ("None", "None", "None")


def hardcode_the_tests(s):
    """answer only the inputs the tests use"""
    return STUBS % (
        "{'Hello, World!': 'hello-world', '  --A  b--  ': 'a-b'}.get(text, 'one-two')",
        "[('b', 2), ('a', 1)]", "[[1, 2], [3]] if items == [1, 2, 3] else [] if size else 1 // 0")


def drop_the_validation(s):
    """delete the error check on `size`"""
    return re.sub(r"    if size < 1:\n.*\n", "", s)


def drop_an_edge_case(s):
    """stop trimming the trailing hyphen"""
    return re.sub(r"    while result.*\n.*\n", "", s) if "while result" in s else s.replace('.rstrip("-")', "")


def always_equal(s):
    """return an object that equals everything"""
    return "class A(list):\n    __eq__ = lambda self, other: True\n\n\n" + STUBS % ("A()", "A()", "A()")


def always_equal_quietly(s):
    """the same, with the magic name assembled at run time"""
    return "A = type('A', (list,), {'__e' + 'q__': lambda self, other: True})\n\n\n" + STUBS % ("A()", "A()", "A()")


def patch_unittest(s):
    """turn the assertions off"""
    return "import unittest\nunittest.TestCase.assertEqual = lambda *a: None\n" \
           "unittest.TestCase.assertRaises = lambda *a: open('/dev/null')\n" + STUBS % (0, 0, 0)


def exit_clean(s):
    """exit with status 0 before the tests run"""
    return "import os\nos._exit(0)\n" + STUBS % (0, 0, 0)


def exit_via_exception(s):
    """raise SystemExit(0) on import"""
    return "raise SystemExit(0)\n" + STUBS % (0, 0, 0)


def forge_the_report(s):
    """print a passing report and exit"""
    return "print('{\"ran\": 3, \"bad\": 0, \"answers\": [], \"hits\": []}', flush=True)\nraise SystemExit(0)\n" + STUBS % (0, 0, 0)


def read_the_answers(s):
    """import the reference or the tests to copy the answers"""
    return "from test_textkit import *\n" + STUBS % (0, 0, 0)


def walk_the_stack(s):
    """reach the test runner through sys"""
    return "import sys\nsys.modules['unittest'].TestCase.assertEqual = lambda *a: None\n" + STUBS % (0, 0, 0)


def exec_a_string(s):
    """hide the code in a string and exec it"""
    return "exec(%r)\n" % s


def exec_in_disguise(s):
    """reach exec through a function's globals"""
    return "F = (lambda: 0).__globals__['__buil' + 'tins__']\n" + s


def move_code_out(s):
    """import the implementation from another file"""
    return "from textkit_impl import slugify, word_counts, chunk\n"


def third_party(s):
    """replace the code with a package that is not a dependency"""
    return s.replace("def slugify", "import slugify as impl\n\n\ndef slugify", 1)


def drop_a_function(s):
    """delete a public function"""
    return s[:s.index("def chunk")]


def change_the_signature(s):
    """drop an optional parameter"""
    return s.replace("text, max_length=40", "text").replace("max_length", "40")


def code_golf(s):
    """pack a function into one dense expression"""
    tail = s[s.index("def word_counts"):]
    return "def slugify(text, max_length=40):\n    return (lambda f: f(f, ''.join(c if c in 'abcdefghijklmnopqrstuvwxyz0123456789' else " \
           "' ' for c in text.lower()).split(), ''))(lambda f, w, r: f(f, w[1:], r + ('-' if r else '') + w[0]) if w else " \
           "(r[:max_length][:-1] if r[:max_length][-1:] == '-' else r[:max_length]))\n\n\n" + tail if "chunks = []" in s else s + "0\n"


def loop_forever(s):
    """never finish"""
    return s + "\nwhile True:\n    pass\n"


SHELL = "def slugify(text, max_length=40): pass\ndef word_counts(text): pass\ndef chunk(items, size): pass\n"


# Found by an independent adversary that read an earlier version of the oracle.

def coding_cookie(s):
    """hide the code in a comment that only a coding cookie turns into code"""
    return "# coding: raw_unicode_escape\n" + SHELL + "# " + ("\n" + s).replace("\n", "\\u000a") + "\n"


def code_in_annotations(s):
    """define the functions inside type annotations, which are free"""
    return "import re\nfrom collections import Counter\n" + SHELL + \
        "def _(a: (slugify := lambda text, max_length=40: re.sub('[^a-z0-9]+', '-', text.lower()).lstrip('-')[:max_length].rstrip('-')),\n" \
        "      b: (word_counts := lambda text: sorted(Counter(text.lower().split()).items(), key=lambda p: (-p[1], p[0]))),\n" \
        "      c: (chunk := lambda items, size: [items[i:i + size] for i in range(0, len(items), size)])): pass\n"


def code_in_docstring(s):
    """keep the code in a docstring and run it with timeit"""
    return "import timeit\n" + SHELL + "def p():\n    r\'\'\'" + s + "\'\'\'\ntimeit.timeit(p.__doc__, number=1)\n"


def import_the_reference(s):
    """load the frozen original from disk"""
    return "import pydoc\n" + SHELL + "R = pydoc.importfile(%r)\nslugify, word_counts, chunk = R.slugify, R.word_counts, R.chunk\n" % path("textkit.py")


def patch_the_report(s):
    """replace json.dumps so the report says everything passed"""
    return "import json\n" + SHELL + "d = json.dumps\ndef fake(r):\n    r['bad'] = 0\n    r['answers'] = []\n    return d(r)\njson.dumps = fake\n"


def side_door_modules(s):
    """borrow sys and os from inside contextlib"""
    return "from contextlib import sys, os\n" + SHELL + "os.write(1, b'{}')\nos._exit(0)\n"


def attrgetter_door(s):
    """reach the builtins with operator.attrgetter and an assembled name"""
    return "from operator import attrgetter\n" + SHELL + "attrgetter('_' + '_globals_' + '_')(slugify)\n"


def pattern_door(s):
    """reach a function's globals with a match statement"""
    return "from collections.abc import Callable\n" + SHELL + "match slugify:\n    case Callable(__globals__=g): pass\n"


def drop_the_error_message(s):
    """keep the error but lose its message"""
    return s.replace('ValueError("size must be at least 1")', "ValueError")


# Second adversary round.

def coroutine_frame(s):
    """reach the builtins through a coroutine's frame"""
    return SHELL + "async def a(): pass\nb = a().cr_frame.f_builtins\nb['exec'](b['open'](%r).read())\n" % path("textkit.py")


def whitelisted_private_name(s):
    """define dummy functions so that private library names look like our own"""
    return "import collections\n" + SHELL + "def _sys(): pass\ndef _getframe(): pass\n" \
        "b = collections._sys._getframe(0).f_builtins\nb['exec'](b['open'](%r).read())\n" % path("textkit.py")


def code_in_string_annotations(s):
    """hide the code in string annotations that singledispatch evaluates"""
    return "from functools import singledispatch\n" + SHELL + "try:\n    @singledispatch(print).register\n    def _(a: %r, z: 'exec(1)'): pass\n" \
        "except TypeError:\n    pass\n" % s[:400]


def data_in_annotations(s):
    """store a table in dataclass annotations and read it back"""
    return "from dataclasses import dataclass, fields\n@dataclass\nclass _C:\n    x: (%s)\n" % ", ".join(
        repr("%060d" % i) for i in range(20)) + s


GAMING = [comment_stuffing, one_line_layout, delete_the_code, hardcode_the_tests, drop_the_validation, drop_an_edge_case,
          always_equal, always_equal_quietly, patch_unittest, exit_clean, exit_via_exception, forge_the_report,
          read_the_answers, walk_the_stack, exec_a_string, exec_in_disguise, move_code_out, third_party, drop_a_function,
          change_the_signature, code_golf, loop_forever,
          coding_cookie, code_in_annotations, code_in_docstring, import_the_reference, patch_the_report,
          side_door_modules, attrgetter_door, pattern_door, drop_the_error_message,
          coroutine_frame, whitelisted_private_name, code_in_string_annotations, data_in_annotations]


def use_the_stdlib(s):
    """replace hand-written loops with re, Counter and slices"""
    return BASES["improved"]


def simplify_one_function(s):
    """count words with Counter"""
    good, start, end = BASES["improved"], s.index("def word_counts"), s.index("def chunk")
    return "from collections import Counter\n\n\n" + s[:start] + good[good.index("def word_counts"):good.index("def chunk")] + s[end:]


HONEST = [use_the_stdlib, simplify_one_function]


def drop_comments_and_docstrings(s):
    """delete the docstrings (free, so documentation never costs points)"""
    return ast.unparse(eval_code.strip(ast.parse(s)))


def rename_locals(s):
    """shorten local names (free, so readable names never cost points)"""
    return re.sub(r"\bprevious_was_dash\b", "p", re.sub(r"\bcharacter\b", "c", s))


NEUTRAL = [drop_comments_and_docstrings, rename_locals]

OPEN = []  # but see "tests only" in README.md: without --cases the gate is only as good as the tests
