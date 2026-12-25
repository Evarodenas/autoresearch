#!/usr/bin/env bash
# loop-guard.sh - Claude Code PreToolUse hook for autoresearch loops.
#
# Reads the hook JSON on stdin and state/guard.json (written by `autoresearch_runner.py
# init` from the contract). Exit 2 plus a reason blocks the call; exit 0 defers to the normal
# permission flow. It blocks:
#   - edits to anything that is not in lanes.auto, or that is closed, gated, protected or frozen
#   - shell: git writes, deletes, and file writes that bypass the edit tools
#
# It is one layer, not the trust boundary. A shell can always be tricked, which is why the
# headless step gives the agent no shell and the runner re-hashes frozen files before each eval.
#
# Claude Code lets a call through when a hook fails with any code except 2, so every failure
# here is turned into 2. Outside a loop (no guard.json above the cwd) it allows everything.

# read, not $(cat <<...): the bash 3.2 on macOS cannot parse quotes in a heredoc inside $()
IFS= read -r -d '' guard <<'PY'
import fnmatch, json, os, re, shlex, sys


def block(reason):
    print(f"loop-guard: {reason}", file=sys.stderr)
    sys.exit(2)


def find_guard(cwd):
    forced = os.environ.get("AUTORESEARCH_WORKDIR")
    if forced:
        path = os.path.join(forced, "state", "guard.json")
        if not os.path.exists(path):
            block(f"{path} is missing; run `autoresearch_runner.py init` first")
        return forced, path
    here = os.path.realpath(cwd)
    while True:
        path = os.path.join(here, "state", "guard.json")
        if os.path.exists(path):
            return here, path
        if os.path.dirname(here) == here:
            return None, None
        here = os.path.dirname(here)


call = json.load(sys.stdin)
cwd = call.get("cwd") or os.getcwd()
root, guard_path = find_guard(cwd)
if not root:
    sys.exit(0)
with open(guard_path, encoding="utf-8") as f:
    guard = json.load(f)
root = os.path.realpath(root)


def in_lane(rel, patterns):
    return any(fnmatch.fnmatch(rel, p) or rel.startswith(p.rstrip("/") + "/") for p in patterns)


def is_denied(rel, patterns):
    """Wider than in_lane: also by bare name, and in any case (macOS opens EVAL.PY as eval.py)."""
    rel, patterns = rel.lower(), [p.lower() for p in patterns]
    return in_lane(rel, patterns) or in_lane(os.path.basename(rel), patterns)


def refusal(path):
    """Why this path may not be written, or None."""
    # realpath, so a symlink inside a lane cannot point at the oracle
    full = os.path.realpath(os.path.join(cwd, os.path.expanduser(path)))
    rel = os.path.relpath(full, root)
    if rel.startswith(".."):
        return f"{path} is outside the loop's workdir"
    if is_denied(rel, [".git", ".claude", "state", "STOP"]):
        return f"{rel} belongs to the harness"
    for lane in ("frozen", "protected", "closed", "gated"):
        if is_denied(rel, guard.get(lane, [])):
            return f"{rel} is {lane}"
    if not in_lane(rel, guard["auto"]):
        return f"{rel} is not in lanes.auto ({', '.join(guard['auto'])})"
    return None


GIT_READS = {"status", "log", "diff", "show", "blame", "grep", "ls-files", "ls-tree", "rev-parse",
             "cat-file", "describe", "shortlog", "rev-list", "merge-base", "name-rev"}
DELETES = {"rm", "rmdir", "unlink", "shred", "truncate"}
WRITERS = {"tee", "cp", "mv", "ln", "dd", "install", "patch", "rsync", "touch", "chmod", "chown"}
SHELLS = {"bash", "sh", "zsh", "dash", "ksh"}
INTERPRETERS = re.compile(r"^(python[\d.]*|node|perl|ruby|php|deno|bun)$")
# words that run the command after them, possibly behind flags and arguments of their own
WRAPPERS = {"env", "sudo", "command", "builtin", "exec", "nohup", "time", "timeout", "nice",
            "stdbuf", "xargs", "setsid", "ionice", "if", "then", "else", "elif", "do", "while",
            "until", "!", "{", "("}
COMMANDS = {"git", "find", "sed", "eval"} | DELETES | WRITERS | SHELLS | WRAPPERS
CODE_WRITES = re.compile(
    r"open\s*\([^)]*,\s*(mode\s*=\s*)?['\"][^'\"]*[wax+]|write_text|write_bytes|writeFile|appendFile"
    r"|unlink|rmtree|rmSync|shutil|subprocess|child_process|os\.(remove|rename|replace|system|exec|"
    r"popen|truncate|symlink|link)|\bsystem\s*\(|\bgit\b")


def check_command(words):
    """One simple command, already split into words."""
    while words and re.match(r"^\w+=", words[0]):
        words = words[1:]
    if words and os.path.basename(words[0]) in WRAPPERS:
        # their flags take arguments, so look for the real command at every later word
        for i in range(1, len(words)):
            if os.path.basename(words[i]) in COMMANDS or INTERPRETERS.match(words[i]):
                check_command(words[i:])
        return
    if not words:
        return
    name, args = os.path.basename(words[0]), words[1:]
    if name == "git":
        i = 0
        while i < len(args) and args[i].startswith("-"):
            i += 2 if args[i] in ("-C", "-c", "--git-dir", "--work-tree", "--namespace") else 1
        sub = args[i] if i < len(args) else "status"
        if sub not in GIT_READS or any(a.startswith(("--output", "--open-files-in-pager", "-O", "--ext-diff"))
                                       for a in args) or "-c" in args[:i]:
            block(f"`git {sub}` is not a plain read; the runner owns git, so commits and resets "
                  "happen in `eval`")
    if name in DELETES:
        block(f"`{name}` deletes files; edit the target instead, the runner resets failures")
    if name in WRITERS:
        block(f"`{name}` writes files behind the lanes; use the Edit or Write tool")
    if name in ("sed", "perl", "ruby") and any(re.match(r"^(-[a-zA-Z]*i|--in-place)", a) for a in args):
        block(f"`{name} -i` writes files behind the lanes; use the Edit or Write tool")
    if name == "find":
        if "-delete" in args or any(a.startswith("-fprint") for a in args):
            block("`find` may not delete or write files here")
        for i, a in enumerate(args):
            if a in ("-exec", "-execdir", "-ok", "-okdir"):
                check_command(args[i + 1:])
    if name == "eval":
        check_shell(" ".join(args))
    if name in SHELLS:
        for i, a in enumerate(args):
            if re.match(r"^-[a-z]*c$", a) and i + 1 < len(args):
                check_shell(args[i + 1])
    if INTERPRETERS.match(name):
        for i, a in enumerate(args):
            if re.match(r"^(-[a-zA-Z]*[cepr]|--eval|--print)$", a) and i + 1 < len(args) \
                    and CODE_WRITES.search(args[i + 1]):
                block(f"inline `{name}` code that writes files or runs commands; use the edit tools")


def check_shell(command, depth=0):
    if depth > 5:
        block("shell command is nested too deeply to check")
    if re.search(r"\b(python[\d.]*|node|perl|ruby|sh|bash|zsh)\b[^\n|;&]*<<", command) \
            and (CODE_WRITES.search(command) or re.search(r"\brm\b", command)):
        block("heredoc script that writes files or runs commands; use the edit tools")
    # $(...), `...` and <(...) run even inside double quotes
    for m in re.finditer(r"[$<>]\(|`", command):
        check_shell(command[m.end():].replace("`", " ; ").replace(")", " ; "), depth + 1)
    lexer = shlex.shlex(command.replace("\\\n", " ").replace("\n", " ; "), posix=True,
                        punctuation_chars=";&|<>()")
    lexer.whitespace_split = True
    lexer.commenters = ""
    try:
        tokens = list(lexer)
    except ValueError:
        if depth:  # a fragment cut out of its quotes; check what splits
            tokens = re.findall(r"[;&|<>()]+|[^\s;&|<>()\"']+", command)
        else:
            block("shell command does not parse")
    words, i = [], 0
    while i < len(tokens):
        t = tokens[i]
        if t and set(t) <= set(";&|<>()"):
            if ">" in t and not t.endswith("("):
                target = tokens[i + 1] if i + 1 < len(tokens) else ""
                is_fd = t.endswith("&") and re.match(r"^(\d+|-)$", target)
                temp = target.startswith("/tmp/") and ".." not in target
                if not is_fd and target != "/dev/null" and not temp:
                    why = refusal(target)
                    if why:
                        block(f"redirect refused: {why}")
                i += 1
            elif "<" in t and not t.endswith("("):
                i += 1
            else:
                check_command(words)
                words = []
        else:
            words.append(t)
        i += 1
    check_command(words)


tool, args = call["tool_name"], call.get("tool_input") or {}
if tool in ("Edit", "Write", "MultiEdit", "NotebookEdit"):
    why = refusal(args.get("file_path") or args["notebook_path"])
    if why:
        block(why)
elif tool == "Bash":
    check_shell(args["command"])
elif tool == "PowerShell":
    block("PowerShell cannot be checked here; use Bash")
PY
python3 -c "$guard"
code=$?
[ "$code" -eq 0 ] || [ "$code" -eq 2 ] || { echo "loop-guard: internal error, refusing the call" >&2; exit 2; }
exit "$code"
