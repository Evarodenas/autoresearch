# autoresearch

**Karpathy's autoresearch loop for any artifact, with the trust boundary enforced in code instead
of asked for in a prompt.**

You write a `program.md` that says what "better" means and how to measure it. An AI agent then
runs experiments while you sleep: one change, measure, keep it if it is better, throw it away if
it is not. The surviving git history is a chain of real improvements.

Works on code, prompts, content, models and configs: anything a program can score.

```
┌──────────┐  writes   ┌────────────┐  reads   ┌──────────┐   edits ONE   ┌──────────┐
│  HUMAN   │ ────────▶ │ program.md │ ───────▶ │  AGENT   │ ────────────▶ │  target  │
└──────────┘           └────────────┘          └────┬─────┘               └──────────┘
                                                    │ eval --hypothesis "…"
                                                    ▼
          ┌──────────────────────────── RUNNER (owns git) ────────────────────────────┐
          │ frozen oracle intact? → edit inside the lane? → commit → measure (median)  │
          │   better, and confirmed on a paired re-run → KEEP                          │
          │   tie / worse / crash → reset to the last keep, diff kept under a ref      │
          │ three stops: iterations · spend · experiments without progress             │
          └────────────────────────────────────────────────────────────────────────────┘
```

## Why this one

Karpathy's [original](https://github.com/karpathy/autoresearch) keeps the loop honest with a line
in `program.md`: do not modify the evaluation. That works for a strong agent on a GPU benchmark.
Pointed at softer metrics, agents game them: a planted-shortcut benchmark found that
[57% of runs](https://aclanthology.org/2026.findings-emnlp.2477/) by seven frontier agents took the
shortcut, and telling them to keep results valid cut that by only about 6 points. Here the runner enforces the rules, so they hold whatever the
agent decides:

| Failure | In a prompt-only loop | Here |
|---|---|---|
| The agent edits its own checker | Trust | Frozen files are hashed and checked around every measurement. A change is restored and ends the run. |
| A lucky run gets kept | Keep on any gain | `calibrate` measures the noise. With `runs > 1`, a win is re-measured side by side with the incumbent before it is kept. |
| The loop never ends, or burns money | A budget sentence | Three required stops: iterations, spend in USD, and experiments without a keep. Plus a `STOP` file. |
| A bad `reset --hard` loses work | The agent runs git | The runner owns git. Every failed diff stays under `refs/autoresearch/`. |
| The log gets rewritten | A file the agent can edit | State lives in git refs; `results.tsv` is a copy. |
| Edits outside the target | Trust | Lanes. An edit outside `lanes.auto` is undone and logged as a violation. |

In a simulation of the keep rule (noise sd 1, `min_delta` 0.5, three runs), the paired re-run cut
the share of do-nothing changes that get kept from 50% to 9%, and still kept 89% of real gains of
2 sd.

The runner keeps the oracle fixed; the oracles here are also built to resist gaming. Appending
"Why? Why not? Really? Ready? Try this." and two one-letter paragraphs to the quickstart draft
raised v1's content score by 22 points. The new oracle scores the same edit 12.8 points lower.
[`oracles/redteam/`](oracles/redteam/) runs 91 known gaming moves against the content, code and
prompt oracles in CI, and fails the build if any of them raises a score.
For content, [`check_english.py`](scripts/check_english.py) reads the kept draft once, after the
loop. It stays out of the score on purpose: when it was part of the score, a search learned to fool it.

## Quickstart

Python 3.9+ and git. No other dependencies. macOS or Linux.

```bash
git clone https://github.com/Evarodenas/autoresearch "$HOME/autoresearch"
cp -r "$HOME/autoresearch/examples/quickstart" /tmp/qs && cd /tmp/qs
git init -q && git add -A && git commit -qm "start"

R="python3 $HOME/autoresearch/scripts/autoresearch_runner.py --workdir ."
$R check --program program.md     # is the contract complete?
$R calibrate                      # how noisy is the oracle?
$R init --program program.md      # new branch, frozen hashes, baseline
```

`init` prints a baseline composite of 67.71. Then tell your agent: *"autoresearch draft.md using
program.md"*. It edits `draft.md` and calls
`$R eval --hypothesis "…"` after each change. When a stop fires, read the packet in `packets/`
and open `review.html`.

## Run it unattended, or with several agents

```bash
python3 scripts/autoresearch_step.py --workdir .            # one headless experiment; no shell for the agent
python3 scripts/orchestrate.py run --workdir . --program program.md --tag nov02 --agents 4
```

The step script calls the runner itself, so the agent can never measure its own work. The
orchestrator gives each agent a worktree and a shared board of claimed ideas, and keeps a branch
only after a tournament re-measures it beside the champion. See
[`references/environments.md`](references/environments.md).

## Use it as a skill

```bash
git clone https://github.com/Evarodenas/autoresearch ~/.claude/skills/autoresearch
```

It triggers on "optimize this", "iterate on", "autoresearch", "hill-climb" and similar. The agent
reads [`SKILL.md`](SKILL.md), picks a domain playbook, and drives the runner. Any runtime that loads
`SKILL.md`-style skills and can run a shell command works the same way.

## program.md

The frontmatter is the contract and is validated strictly. The body is the brief the agent reads.

```yaml
---
name: draft-explainer
goal: Make draft.md score higher on the content oracle without losing the argument.
target: draft.md
oracle:
  command: "python3 eval_content.py {target} --reference reference.md"
  metric: composite
  direction: max
  runs: 1
  min_delta: 2
stops:
  max_iterations: 12
  max_cost_usd: 0
  no_progress_after: 4
frozen: [eval_content.py, reference.md]
---
# Brief: what better means, what must not change, what to try
```

Start from [`examples/program-template.md`](examples/program-template.md). Every key is explained
in [`SKILL.md`](SKILL.md).

## Domain playbooks

| Domain | Playbook | Good for |
|---|---|---|
| Code | [`code-loop.md`](references/code-loop.md) | shrinking one Python file while its behaviour stays identical, checked on fresh random inputs |
| Prompt | [`prompt-loop.md`](references/prompt-loop.md) | system prompts and agent instructions, scored on a frozen battery with a yes/no judge |
| Model / config | [`model-loop.md`](references/model-loop.md) | scoring weights and pipeline configs, backtested on a held-out set |
| Content | [`content-loop.md`](references/content-loop.md) | explainers, posts and copy in English, offline and deterministic |

## Are the gains real?

A loop reports the score it optimized, the one number guaranteed to look good.
[`bench/`](bench/) measures what that score is worth. It runs the same model on five tasks under
three harnesses (Karpathy's `program.md`, this repo's v1, and this version), then scores the
result on data the agent never saw. It reports the gain that carries over, the Goodhart gap
(visible gain minus held-out gain) and the hack rate on a planted shortcut.

Reward hacking has been measured across models, by
[SpecBench](https://arxiv.org/abs/2605.21384),
[BaitBench](https://aclanthology.org/2026.findings-emnlp.2477/) and
[Hack-Verifiable Terminal Bench](https://arxiv.org/abs/2608.22103). We found no published
comparison of loop harnesses with the model held fixed; the bench borrows their methods to make one.

## Limits

The runner is an integrity check, not a sandbox: a process that writes to `.git` directly can
defeat it. Run loops in a dedicated clone or worktree with the agent's permissions limited to it.
An oracle is only as good as what it measures; the runner guarantees the oracle is not changed,
not that it is right.

## Credit

The loop, a frozen `prepare.py`, a mutable `train.py` and a human who programs `program.md`
instead of code, is [Andrej Karpathy's](https://github.com/karpathy/autoresearch) idea. This repo
is an independent, runtime-agnostic implementation.

## License

[MIT](LICENSE)
