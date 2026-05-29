# Quickstart example

A deliberately mediocre `draft.md` plus a `program.md` that targets it. Use this
to see the loop end-to-end in under a minute.

## 1. Baseline

```bash
pip install -r ../../requirements.txt      # installs textstat
python ../../scripts/autoresearch_runner.py --program program.md --baseline-only
```

This prints the starting composite content score for `draft.md` and logs it to
`results.tsv`.

## 2. Run the loop

Point your agent (Claude Code or any runtime that loads the skill) at this
folder and ask:

> autoresearch draft.md using program.md

The agent will form one hypothesis at a time, edit `draft.md`, re-run the
evaluator, keep improvements (git commit) and revert regressions
(`git reset --hard`), logging each attempt to `results.tsv`.

## 3. Review

```bash
python ../../scripts/generate_review.py . --static review.html
open review.html      # or: xdg-open / start, depending on your OS
```

You'll get a self-contained dashboard: metric progression, hit rate, and an
expandable card per experiment.
