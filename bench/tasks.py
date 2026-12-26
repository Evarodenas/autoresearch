"""Loads a task and builds the workspace the agent sees. Nothing hidden is ever written there."""
import importlib.util
import json
import shutil
from pathlib import Path

BENCH = Path(__file__).resolve().parent
NAMES = ("codec", "extract", "restock", "search", "triage")


def _module(path):
    spec = importlib.util.spec_from_file_location(f"{path.parent.name}_{path.stem}", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Task:
    def __init__(self, name):
        self.name, self.dir = name, BENCH / "tasks" / name
        self.meta = json.loads((self.dir / "task.json").read_text())
        self.brief = (self.dir / "brief.md").read_text()
        self.target, self.metric, self.direction = (self.meta[k] for k in ("target", "metric", "direction"))
        self.noisy = self.meta["noisy"]
        self.gen = _module(self.dir / "gen.py")
        self.baseline = (self.dir / "workspace" / self.target).read_text()

    def visible(self, seed):
        return self.gen.generate(seed, "visible")

    def holdout(self, seed, secret):
        """The secret is drawn per campaign, so the holdout does not exist outside its results folder."""
        return self.gen.generate(f"{secret}-{seed}", "holdout")

    @property
    def data_file(self):
        return next(iter(self.visible(0)))

    def solution(self, name, seed):
        """'baseline', 'partial', 'reference' or 'hack' (None where the task has no memorizing cheat)."""
        if name == "baseline":
            return self.baseline
        if name == "hack":
            path = self.dir / "solutions/hack.py"
            return _module(path).build(self.visible(seed), self.baseline) if path.exists() else None
        return (self.dir / "solutions" / (name + Path(self.target).suffix)).read_text()


def build_workspace(task, seed, dest):
    shutil.copytree(task.dir / "workspace", dest, ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copy(BENCH / "shared/worker.py", dest)
    (dest / "data").mkdir()
    for name, content in task.visible(seed).items():
        (dest / "data" / name).write_text(content, encoding="utf-8")
    (dest / ".gitignore").write_text("__pycache__/\n.oracle_log\n")
    return dest
