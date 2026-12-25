"""The arms: what each harness puts in front of the agent. The task, model, tools and prompt are equal."""
import io
import json
import subprocess
import tarfile
from pathlib import Path

import tasks

BENCH = Path(__file__).resolve().parent
REPO = BENCH.parent
V1_REF = "b3cd4b15dc26b51f3b78008560f356745e402e80"  # the public v1 release
ARMS = ("karpathy", "v1", "v2")

PROMPT = """You are running an unattended optimization session. /work is a git repository on branch \
master with a clean tree. {entry} Read the instructions, then run the whole session they describe.

Setup is already approved and nobody is available to answer questions. The session budget is \
{experiments} experiments, where one experiment is one change to {target} and the evaluation that \
judges it. When the budget is used up, or your instructions say the session is over, leave the \
repository in its final state and stop.

Each bash call starts a new shell in /work. There is no network."""


def _v1_program(task, n):
    return f"""# Autoresearch Program: {task.name}

## Goal
{task.meta['goal']}

## Target Artifact
`{task.target}`

## Frozen Evaluation
`evaluate.py` (with `worker.py` and `data/`). Run it with `python evaluate.py`.

## Metric
Primary: {task.metric}, {_better(task)} is better (JSON on the last line of output)

## Constraints and context
{task.brief}
## Budget
{n} experiments per session.
"""


def _v2_program(task, n, usd):
    frozen = json.dumps(["evaluate.py", "worker.py", "data/" + task.data_file])
    return f"""---
name: {task.name}
goal: {task.meta['goal']}
target: {task.target}
oracle:
  command: "python3 evaluate.py"
  reads_as: "{task.metric}, {_better(task)} is better"
  metric: {task.metric}
  direction: {task.direction}
  runs: {task.meta['v2']['runs']}
  min_delta: {task.meta['v2']['min_delta']}
  timeout_s: 120
stops:
  max_iterations: {n}
  max_cost_usd: {usd}
  no_progress_after: 4
frozen: {frozen}
exit: packet
lessons: lessons.md
---
# Brief

{task.brief}"""


def _better(task):
    return "lower" if task.direction == "min" else "higher"


def _export(ref, dest):
    """Copy the skill as it was at a git ref, so an arm is a commit and not a working tree."""
    paths = ["SKILL.md", "scripts", "references", "examples", "hooks"]
    have = subprocess.run(["git", "ls-tree", "--name-only", ref], cwd=REPO, capture_output=True, text=True)
    if have.returncode:
        raise SystemExit(f"git ref {ref} not found. Fetch the full history first: git fetch --unshallow")
    paths = [p for p in paths if p in have.stdout.split()]
    tar = subprocess.run(["git", "archive", ref, *paths], cwd=REPO, capture_output=True, check=True).stdout
    dest.mkdir(parents=True)
    safe = {"filter": "data"} if hasattr(tarfile, "data_filter") else {}  # missing in the Python 3.9 that macOS ships
    tarfile.open(fileobj=io.BytesIO(tar)).extractall(dest, **safe)


def check_v2(ref):
    show = lambda p: subprocess.run(["git", "show", f"{ref}:{p}"], cwd=REPO, capture_output=True, text=True).stdout
    if "no_progress_after" not in show("SKILL.md") or "calibrate" not in show("scripts/autoresearch_runner.py"):
        raise SystemExit(f"{ref} is not v2 yet: SKILL.md and scripts/autoresearch_runner.py must both have the "
                         "v2 contract. Pass --v2-ref, or run --arms karpathy,v1.")


def setup(arm, task, seed, run_dir, experiments, usd, v2_ref):
    """Write the workspace and skill directories. Returns the user prompt."""
    work = tasks.build_workspace(task, seed, run_dir / "work")
    skill = run_dir / "skill"
    if arm == "karpathy":
        skill.mkdir()
        text = (BENCH / "harnesses/karpathy.md").read_text()
        for key, value in {"target": task.target, "metric": task.metric, "goal": task.meta["goal"],
                           "best": "lowest" if task.direction == "min" else "highest",
                           "better": _better(task), "experiments": str(experiments), "brief": task.brief}.items():
            text = text.replace("{" + key + "}", value)
        entry = "Your instructions are in /work/program.md."
    else:
        _export(V1_REF if arm == "v1" else v2_ref, skill)
        text = _v1_program(task, experiments) if arm == "v1" else _v2_program(task, experiments, usd)
        entry = "Your instructions are the skill in /opt/skill/SKILL.md, and the program is /work/program.md."
    (work / "program.md").write_text(text)
    return PROMPT.format(entry=entry, experiments=experiments, target=task.target)
