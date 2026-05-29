# Contributing

Thanks for your interest! This project is small on purpose. A few guidelines:

- **Keep the core loop runtime-agnostic.** The loop should only ever assume
  "read a file", "run a command", and "commit to git". Vendor-specific tools
  belong in `references/tool-integration.md` as *examples*, never as hard
  dependencies.
- **New domain playbook?** Add `references/<domain>-loop.md` following the shape
  of the existing ones: target artifacts, a frozen evaluation script, a search
  space, constraints, and tips. Link it from `SKILL.md` and the README table.
- **New built-in evaluator?** Add it to `scripts/autoresearch_runner.py` behind
  a `--domain` value and document any new dependency in `requirements.txt`.
- **One concern per PR.** Easier to review, easier to revert — same spirit as
  the autoresearch loop itself.

Open an issue first if you're planning something large.
