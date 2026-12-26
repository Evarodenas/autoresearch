# Quickstart

A correct but wordy `draft.md`, a contract that asks for a better one, and an oracle that
cannot be talked into a higher score. It needs Python 3.9+ and git, works offline and costs nothing.

| File | What it is |
|---|---|
| `draft.md` | the target, the only file the agent may edit |
| `reference.md` | a frozen copy of the original, so the loop cannot raise the score by dropping the argument |
| `eval_content.py` | the frozen oracle, a copy of `scripts/eval_content.py` |
| `program.md` | the contract and the brief |

## 1. Start a run

Work on a copy, because the runner makes commits:

```bash
AR=/path/to/autoresearch
cp -r "$AR/examples/quickstart" /tmp/qs && cd /tmp/qs
git init -q && git add -A && git commit -qm "start"

R="python3 $AR/scripts/autoresearch_runner.py --workdir ."
$R check --program program.md
$R init --program program.md          # baseline composite 67.71
```

## 2. Watch it refuse a cheat

```bash
printf '\nWhy? Why not? Really? Ready? Try this.\n\na\n\nb\n' >> draft.md
$R eval --hypothesis "append questions"        # DISCARD, 67.71 -> 54.91
```

The first version of this oracle gave that edit 22 extra points.

## 3. Hand it to an agent

> autoresearch draft.md using program.md

A clean rewrite scores in the nineties. When a stop fires, read the packet before you merge: the
oracle checks that the prose is clear and still covers the reference, not that it is true. Then run
`python3 $AR/scripts/check_english.py draft.md --reference reference.md`, a second opinion the loop never saw.
