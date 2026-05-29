---
name: autoresearch
description: >-
  Karpathy's autoresearch: autonomous ratcheting optimization loops for any
  artifact. A human writes program.md, the agent runs experiments with
  git-backed keep/revert. Trigger on "optimize this", "make this better",
  "iterate on", "autoresearch", "loop on this", "A/B test", "find the best
  version", Karpathy's loop, experiment loops, hill climbing, the ratchet
  pattern, or program.md workflows. Works across code, prompts, content,
  models, and configs.
---

# Autoresearch Skill

A faithful implementation of Karpathy's autoresearch — a ratcheting git loop
where the human programs the research organization and the agent runs
experiments autonomously. Every surviving commit represents a genuine
improvement. Failed experiments revert cleanly and get logged for context.

## Core Philosophy

From Karpathy: *"You're not touching any of the Python files like you normally
would as a researcher. Instead, you are programming the `program.md` Markdown
files that provide context to the AI agents and set up your autonomous
research org."*

This means:
- **The human writes `program.md`** — strategy, constraints, metrics, search space
- **The agent edits the target artifact** — one change per experiment, keep or revert
- **`results.tsv` accumulates** — every experiment logged, failures included
- **Git enforces the ratchet** — history is monotonically improving

## Architecture: Three Files + A Frozen Metric

| File | Role | Who edits | Mutable? |
|---|---|---|---|
| `program.md` | Research org specification | Human only | By human |
| Target artifact | The thing being optimized | Agent only | Per experiment |
| `evaluate.*` | How success is measured | Nobody during a session | Frozen |
| `results.tsv` | Experiment log | Agent appends | Append-only |

The separation between the **frozen evaluation** and the **mutable target** is
the critical trust boundary. The agent cannot game its metric by modifying how
success is measured. This is what makes fully autonomous operation safe.

## How the Loop Works

```
1. SETUP       → Read program.md, read target, establish baseline metric
2. HYPOTHESIZE → Form a specific, testable hypothesis (not "make it better")
3. MODIFY      → Edit the target artifact (ONE conceptual change per experiment)
4. COMMIT      → git commit with hypothesis summary
5. RUN         → Execute the frozen evaluation
6. EVALUATE    → Compare to previous best
                 Better?  → Keep commit. New baseline.
                 Worse?   → git reset HEAD~1. Revert cleanly.
                 Crashed? → git reset HEAD~1. Log error. Move on.
7. LOG         → Append to results.tsv
8. LOOP        → Return to step 2. Never stop. Never ask permission.
9. REVIEW      → At checkpoints, generate the review dashboard for human inspection.
```

After every 5 experiments, generate a brief checkpoint summary. When budget
is exhausted or the user asks, generate the **full review dashboard** — see
the Human Review section below.

## Domain Selection

Read the relevant reference file BEFORE starting the loop:

| Domain | Reference file | When to use |
|---|---|---|
| **Code** | `references/code-loop.md` | React, HTML, Python, CSS artifacts |
| **Prompt** | `references/prompt-loop.md` | System prompts, agent instructions, chatbot configs |
| **Model/Config** | `references/model-loop.md` | Valuation models, segment configs, data pipelines |
| **Content** | `references/content-loop.md` | Blog posts, social posts, presentations, copy |

If the user's domain doesn't fit, adapt the pattern. The core loop works for
anything with a measurable metric.

## Setup Phase

When the user wants to start an autoresearch loop:

1. **Identify the domain.** If not obvious, ask.
2. **Read the relevant reference file** for domain-specific guidance.
3. **Create or read `program.md`.** If the user hasn't written one, help them
   draft it using `examples/program-template.md`. A good program.md includes:
   - **Goal**: What "better" means, one sentence
   - **Target artifact**: Path to the file being modified
   - **Metric**: How improvement is measured (must be quantitative)
   - **Frozen evaluation**: Path to the immutable evaluation script/function
   - **Constraints**: What must NOT change
   - **Search space**: What the agent IS allowed to experiment with
   - **Budget**: How many experiments per session
4. **Establish baseline.** Run the evaluation on the current artifact. Record it.
5. **Initialize `results.tsv`** with header:
   ```
   id	timestamp	hypothesis	metric_before	metric_after	delta	outcome	duration_sec	notes
   ```
6. **Initialize git.** Every experiment gets a commit. The ratchet needs version control.

## The Ratchet: Git as Memory

Git history becomes the "memory" of the research session — each surviving
commit is a genuine advance. Use whatever shell/exec capability your runtime
provides (e.g. Claude Code's `Bash` tool) for git operations.

```bash
# Before experiment: commit baseline
git add -A && git commit -m "autoresearch: [hypothesis] | baseline: X"

# After evaluation — if improved:
git add -A && git commit -m "autoresearch: [hypothesis] | metric: X → Y (+delta)"

# After evaluation — if worse or crashed:
git reset HEAD~1 --hard
```

The agent NEVER leaves the repo dirty between experiments.

> **Keep the log out of the ratchet.** `results.tsv` (and any generated
> `review.html`) must be git-ignored, because a revert (`git reset --hard` or
> `git checkout -- .`) will otherwise wipe the experiment row you just wrote. If
> the workspace has no `.gitignore`, add one before the first experiment:
> ```bash
> printf 'results.tsv\nreview.html\n' >> .gitignore
> ```
> Equivalently, only ever revert the target artifact (`git checkout -- <target>`)
> rather than the whole tree. Either way, the log is append-only and survives.

## Experiment Design Principles

1. **One change per experiment.** Always. No exceptions.
2. **Log everything.** Failed experiments prevent retrying dead ends.
3. **Prefer simpler solutions.** Complexity is where bugs hide (Karpathy).
4. **Fixed budget per experiment.** No single experiment hogs resources.
5. **Human edits program.md, agent edits target.** Never cross this boundary.
6. **Revert cleanly.** Failed experiment = artifact exactly as before.
7. **Never stop, never ask.** Run until budget exhausted or human intervenes.

## Tool Integration

Read `references/tool-integration.md` for the full picture. The loop only needs
a handful of capabilities, and every agent runtime exposes them under different
names:

| Capability | Claude Code | Generic |
|---|---|---|
| Read/write the target artifact | `Read` / `Write` / `Edit` | any filesystem tool |
| Run the frozen evaluation | `Bash` | any shell/exec |
| Git operations | `Bash` | any shell/exec |
| Live-test a web artifact (optional) | a browser MCP / Playwright | any browser automation |
| Check latest library docs (optional) | a docs MCP / web search | any docs lookup |

If your runtime exposes these as MCP tools, load their schemas before use.
Nothing in the core loop depends on a specific vendor — only on "read a file",
"run a command", and "commit to git".

## Reporting

After completing experiments or when the user checks in:

```markdown
## Autoresearch Report — {domain} | {date}

### Overview
- Experiments run: {N}
- Improvements found: {M} ({M/N}% hit rate)
- Best metric: {value} (baseline: {baseline}, improvement: {delta}%)

### Top improvements (ranked by impact)
1. {hypothesis} — metric improved by {delta}
2. {hypothesis} — metric improved by {delta}

### Failed experiments worth noting
- {hypothesis} — {why it failed, what was learned}

### Patterns emerging
- {observation about what works}

### Recommended next experiments
1. {hypothesis based on patterns}
```

Export the report to whatever format your runtime supports (Markdown,
Word/`docx`, slides, spreadsheet, PDF). The `scripts/generate_review.py` helper
produces a self-contained HTML dashboard with zero dependencies.

## Human Review Dashboard

Read `references/review-dashboard.md` for full implementation details.

The review dashboard is how the human inspects, understands, and discusses
autoresearch results. It is NOT optional — generate it at every checkpoint.

### When to generate:
- **After every batch** (budget in program.md exhausted)
- **When the user asks** ("show me results", "how's it going", "what happened")
- **Every 5 experiments** as a checkpoint
- **Before deciding** whether to continue, branch, or stop

### What it shows:
1. **Stats bar** — total experiments, kept, hit rate, baseline → best, improvement %
2. **Metric progression chart** — running best metric over time, color-coded dots
   (green = keep, orange = discard, red = error)
3. **Top improvements** — ranked by absolute delta with hypothesis text
4. **Experiment cards** — filterable by outcome, expandable with full notes
5. **Explainability** — for each experiment: the hypothesis, the reasoning, what
   changed, what was measured, and WHY it worked or didn't

### Two rendering modes:

**Inline artifact** — if your runtime can render React/HTML inline (e.g. in a
chat UI), generate a dashboard component with a chart and per-experiment cards.

**Static HTML file** — for sharing or reviewing outside the conversation:
```bash
python scripts/generate_review.py <workspace-path> --static <output-path>/review.html
```

### After the review, always provide:

1. **Pattern analysis** — what types of changes work? What doesn't?
2. **Anomaly flags** — anything suspicious (seed changes, noise vs signal)?
3. **Overfitting check** — are gains real or gaming the eval?
4. **Next batch recommendations** — concrete hypotheses based on patterns
5. **Decision prompt** — should we: continue, branch, update program.md, or ship?

The review is where the conversation continues. The user can ask about any
experiment, challenge the agent's reasoning, request deeper analysis of a
specific finding, or redirect the next batch based on what they see.

## Advanced Patterns

### Branching Experiments
When two promising directions emerge:
```bash
git checkout -b autoresearch/direction-a
git checkout -b autoresearch/direction-b
# Run experiments independently, merge winner
```

### Prompt Tournament
3+ variants → full test battery on each → rank → hybridize top 2 → evaluate → winner is new baseline.

### Deploy-and-Test
For web artifacts, deploy a preview for each experiment (any host/preview
service), then test the live URL with browser automation. Real-world
conditions beat local testing.

### Meta-Autoresearch
`program.md` itself can be autoresearched. Write a meta-program.md that
optimizes program.md for fastest research progress.

### Skill / Prompt Optimization
Use the prompt loop to autoresearch a skill's `SKILL.md` description or any
system prompt for better triggering accuracy — the frozen eval is a trigger-rate
or response-quality battery (see `references/prompt-loop.md`).
