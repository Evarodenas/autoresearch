---
name: autoresearch
description: >-
  Karpathy's autoresearch with an enforced trust boundary: the human writes program.md (oracle,
  three stops, lanes, frozen files), the agent edits one target and calls the runner, which owns
  git, measures, keeps or discards, and writes a review packet. Use for optimize, iterate,
  autoresearch, hill-climb, "find the best version" or program.md requests with a metric a
  program can compute.
---

# Autoresearch

Karpathy: *"You're not touching any of the Python files like you normally would as a researcher.
Instead, you are programming the `program.md` Markdown files that provide context to the AI agents
and set up your autonomous research org."* The agent edits one artifact, measures, keeps or
discards, and never stops to ask. Git history is the memory: every surviving commit is a real
improvement.

Three rules make that safe to leave running: **no oracle, no loop; three stops, always; the
checker stays out of the agent's reach.** The runner enforces them. You do not have to trust the
agent to.

## Who does what

| Piece | Who | Rule |
|---|---|---|
| `program.md` | human | The contract and the brief. The agent never edits it. |
| the target | agent | One conceptual change per experiment, only inside `lanes.auto`. |
| the oracle (`oracle.command`, `frozen:`) | nobody, during a run | Hashed at `init`, checked before and after every oracle run. A change is restored and ends the run. |
| git | the runner | **The agent never runs git.** `eval` commits, measures, then keeps or resets. |
| `results.tsv`, `state/`, `packets/`, `lessons.md`, `run.log` | the runner | Kept out of git, so a reset never wipes the log. The real state lives in `refs/autoresearch/<tag>/`; editing these copies changes nothing. |

## The loop

```
init  → validate the contract · new branch autoresearch/<tag> · hash frozen files
        · run the oracle = baseline · results.tsv row 0 · print lessons
loop  → read the brief, the tail of results.tsv and lessons.md
        hypothesize ONE change (not "make it better") → edit the target
        eval --hypothesis "…" --notes "…"
          runner: stopped? · frozen files intact? · changed paths inside lanes.auto? · commit
            → oracle (median of `runs`, killed after `timeout_s`)
            better by ≥ min_delta → with runs > 1, re-measured side by side with the incumbent
                                    → confirmed: KEEP (new best) · not confirmed: DISCARD
            within min_delta      → DISCARD, unless --tie-keep "why it is simpler"
            worse                 → DISCARD → reset to the pre-experiment commit
            crashed / unreadable  → CRASH   → same reset, reason logged
            outside the lane      → VIOLATION → edit undone, lesson written
          → results.tsv row · stop check · a checkpoint line every 5 experiments
        repeat until a stop fires. Never pause to ask "should I continue?".
stop  → packet + review.html · any further eval exits 6
```

Failed diffs are not lost: each one stays under `refs/autoresearch/<tag>/<id>` (`git show <ref>`).

**Stops.** All three are required in `program.md`: `max_iterations`, `max_cost_usd` and
`no_progress_after` (experiments in a row without a keep). Crashes and violations count as
experiments for both counters. The kill switch: `touch STOP` in the workdir, or `state/<name>.STOP`.

**Noise.** One run and "keep any gain" ratchets on luck. Run `calibrate` first: it measures the
oracle on the unchanged target and suggests `runs` and `min_delta`. With `runs > 1`, an apparent
win is measured again against the incumbent on fresh runs in alternating order, and kept only if
the paired gain still clears `min_delta`. In a simulation (noise sd 1, `min_delta` 0.5, `runs` 3)
this cut the keep rate for changes that do nothing from 50% to 9%, while still keeping 89% of
real 2 sd gains.

## Commands

```bash
R="python3 <this skill>/scripts/autoresearch_runner.py --workdir <repo>"
$R check     --program program.md     # validate the contract; refuses without oracle or stops (exit 2)
$R calibrate [--runs 5]               # oracle noise on the unchanged target → suggested runs and min_delta
$R init      --program program.md [--tag nov02]   # clean tree required; the branch must not exist
$R eval      --hypothesis "…" [--notes "…"] [--cost-usd 0.0] [--tie-keep "why simpler"]
$R status                             # one summary line, the stops, the lessons
$R packet                             # write the packet and review.html now
$R revert    --id N --lesson "…"      # undo a wrong keep: git revert, lesson, re-measure
```

Exit codes: **0** normal (keep, discard and crash are all normal outcomes) · **2** refused (bad
contract, nothing to evaluate, no run) · **3** lane violation or frozen tamper · **4** another
runner holds the lock · **6** the run has stopped.

Setup, once per repo: commit the target, the oracle and `program.md` on a clean tree. Then
`check` → fix whatever it refuses → `calibrate` → set `runs` and `min_delta` → `init`. Confirm the
baseline with the human once. After that the loop runs until a stop fires or the human
interrupts (Karpathy: *"The loop runs until the human interrupts you, period."*).

## program.md: the contract

The frontmatter is validated strictly: unknown keys are refused (prefix your own with `x-`), so a
misspelt `min_delta` cannot be ignored in silence. The body is the brief, passed to the agent
as written.

```yaml
---
name: draft-explainer            # lowercase slug
goal: Make draft.md score higher on the content oracle without losing the argument.
target: draft.md                 # one path or a list; this is lanes.auto unless lanes says otherwise
oracle:
  command: "python3 eval_content.py {target} --reference reference.md"
  reads_as: "composite 0-100, higher is better; a proxy for clear prose that keeps reference.md, not judgement"
  metric: composite              # key in the JSON the oracle prints
  direction: max                 # max | min
  runs: 1                        # median of N runs; noisy oracles (LLM judges, timings) need 3
  min_delta: 2                   # gains smaller than this are ties; for content keep it at 2 or more
  timeout_s: 600                 # the kill (Karpathy kills at 10 minutes)
stops:
  max_iterations: 12
  max_cost_usd: 2                # 0 means free oracles only
  no_progress_after: 4
frozen: [eval_content.py, reference.md]   # scripts named in oracle.command are frozen even if left out
protected: ["notes/*"]           # extra never-touch patterns
lanes:                           # optional; closed beats gated beats auto
  auto: [draft.md]
  gated: []
  closed: [README.md]
exit: packet                     # packet | pr (the packet then says to push and open a PR)
lessons: lessons.md
---
# Brief: what "better" means, what must not change, what to try
```

Always protected, whatever the lanes say: `program.md`, `evaluate*`, `tests`, `.gitignore`,
`.gitattributes`. `examples/program-template.md` is the full template.

**Oracle output.** The last stdout line is a JSON object holding the `metric` key, or a
Karpathy-style `val_bpb: 1.234567` line. An oracle that spends money adds `cost_usd` to that JSON
and the runner counts it toward `max_cost_usd`; pass `--cost-usd` for spend the oracle cannot
see. A non-zero exit or unreadable output is a `crash`. The runner substitutes `{target}` and
`{workdir}` in `oracle.command` and keeps the last run's output in `run.log`.

## Domain references: read one before the first hypothesis

| Domain | File | Oracle shape |
|---|---|---|
| Code | `references/code-loop.md` | `scripts/eval_code.py`: one Python file, behaviour held fixed against a frozen copy (`--reference`, with `--cases` as the strong gate), then fewer syntax-tree nodes wins |
| Prompt | `references/prompt-loop.md` | `scripts/eval_prompt.py`: a frozen battery where each case has criteria and `foils`, checked by a yes/no judge. Current Claude models take no `temperature`, so the judge is noisy: `runs: 3` and `min_delta` from `calibrate` |
| Model / config | `references/model-loop.md` | a backtest, with a held-out set the loop never sees |
| Content | `references/content-loop.md` | `scripts/eval_content.py --reference`: clarity, economy, variety and rhythm, scaled down for lost content or padding; offline and deterministic. `min_delta: 2`, because smaller gains are where garbled edits slip in. After the loop, run `scripts/check_english.py` once on the kept draft and report what it flags in the packet review |

Anything with a metric a program can compute fits. Anything without one is not a loop yet: write
the oracle first. That is the human's job, and the most important edit of the run.

## Experiment design

1. **One change per experiment.** Two changes means no attribution.
2. **Specific hypotheses.** "A hook of 25 words or fewer raises readability", not "improve the hook".
3. **Never retry a discarded or crashed hypothesis.** `results.tsv` is the memory: read it first.
   The runner refuses to measure a version it has already measured.
4. **Simpler is better.** A tiny gain that adds ugly code is not worth keeping. Equal score with
   less code is: say so with `--tie-keep`. A tie kept as simpler never lowers the bar.
5. **Structural before micro.** The first experiments move the metric most. Binary-search a
   parameter only once the direction is known.
6. **A crash from a typo: fix it and re-run. A crash from the idea: log it and move on.** After
   three failed fixes, drop the idea.
7. **Obey `lessons.md`.** One constraint per past correction. The runner writes one on every
   violation; the human adds one with `revert --id N --lesson "…"` whenever a keep was wrong.

## The packet

`packets/<YYYY-WW>-<name>.md` turns the score into a decision:

- **Auto lane:** what was kept, one commit each. `git revert <sha>` undoes one.
- **Decision lane:** ship the branch or drop it; `revert --id N` for a wrong keep; the discards
  worth a second look.
- **Program lane:** where the score can and cannot move. No progress means the brief is the
  bottleneck; zero keeps means check the oracle; still climbing at the cap means raise it.
- **Closed:** `program.md`, the oracle, tests and the log. Never, at any score.

`review.html` (from `scripts/generate_review.py`) shows the same run: the branch's score over
time, filterable experiment cards and the top improvements.

After the packet, give the human: which hypothesis families worked, anomaly flags (gains under
twice `min_delta`, seed-like changes), an overfitting check (gains that only appear on one slice
of the oracle's data), next-batch hypotheses, and the decision: continue, branch, edit
`program.md`, or ship.

## Unattended and parallel runs

These are set up by the human, not started by the agent inside a loop.

- **One agent, headless:** `scripts/autoresearch_step.py --workdir <repo>` runs one experiment
  after `init`. The model is called twice with no shell (propose with read-only tools, then edit),
  and the script calls `eval` itself with the model's real cost. The agent cannot run the oracle
  or git, so it cannot re-roll a score. Run it from a loop or cron; `examples/LOOP.md` has both.
- **Many agents:** `scripts/orchestrate.py run --workdir <repo> --program program.md --tag nov02
  --agents 4`. One worktree per agent, a shared board of claimed ideas and lessons, and the stops
  in `program.md` apply to all agents together. After each round a tournament re-measures every
  branch head beside the champion, confirms the best on fresh runs, then grafts the others' keeps
  only where each adds `min_delta`. Parallel saves time, not money.
- **Interactive guard:** `hooks/loop-guard.sh` as a Claude Code PreToolUse hook refuses edits
  outside `lanes.auto`, git writes and deletes, with the reason. Neither script needs
  `--dangerously-skip-permissions`.

`references/environments.md` covers setup, the three layers against cheating, and when parallel
does not help.

## Limits

This is an integrity check, not a sandbox. A process that writes to `.git` directly can defeat
it. Run the loop in a dedicated clone or worktree, with your runtime's permissions restricted to
the workdir. macOS and Linux only (on Windows, use WSL).

## Advanced patterns

- **Branching.** Two promising directions by hand: `init --tag nov02-a` and `init --tag nov02-b`,
  each in its own worktree (the lock is per workdir), then merge the winner. `orchestrate.py`
  automates this.
- **Prompt tournament.** Three or more variants, the full battery on each, hybridize the top two.
- **Meta-autoresearch.** `program.md` itself as the target; the oracle is keeps per experiment
  over a fixed batch.
- **Skill optimization.** A SKILL.md description as the target, with a trigger-rate battery as
  the oracle.
