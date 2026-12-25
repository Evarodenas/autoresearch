# Running the loop unattended

Two ways to run a contract without a person in the chat. Both start from a repo where
`program.md`, the target and the oracle are committed and `check` passes. Set `SKILL` to this
repo's path and `REPO` to an absolute path.

## One agent, one step per tick

For cron, a scheduler, or a Loop Kit `step`: each call is one experiment, then it exits.

```bash
python3 $SKILL/scripts/autoresearch_runner.py --workdir $REPO init --program program.md --tag nov02
python3 $SKILL/scripts/autoresearch_step.py   --workdir $REPO --model sonnet --step-budget-usd 0.50
```

Stop calling it when it exits 6. A cron line that does so:

```cron
*/20 * * * * test -e $REPO/state/done || { python3 $SKILL/scripts/autoresearch_step.py --workdir $REPO --model sonnet >> $REPO/state/step.log 2>&1; [ $? -ne 6 ] || touch $REPO/state/done; }
```

cron does not expand variables from your shell: write the paths out. A tick that lands while the
last step is still running exits 4 and does nothing. The step also refuses to start when the tree has uncommitted changes, so do not edit in the same checkout.

## Several agents at once

```bash
python3 $SKILL/scripts/orchestrate.py run --workdir $REPO --program program.md --tag nov02 \
    --agents 4 --model sonnet --step-budget-usd 0.50
```

It runs until a stop fires, then writes `packet.md` and `results.tsv` to
`<repo>-nov02-org/` beside the repo. The result is the branch `autoresearch/nov02`. Your
checkout is not touched, so you can keep working.

| Need | Do |
|---|---|
| Look in while it runs | `orchestrate.py status --workdir $REPO --tag nov02` |
| Stop after the current steps | `touch <repo>-nov02-org/board/STOP` |
| Stop now | Ctrl-C or `kill`; everything kept so far is on a branch |
| Continue after either | the same `run` command with `--resume` |
| Give worktrees `node_modules`, a venv or data | `--link node_modules --link data` (shared, so read-only in spirit) |
| Oracle measures time, or needs the only GPU | `--exclusive-oracle` |
| Remove the worktrees afterwards | `orchestrate.py clean --workdir $REPO --tag nov02` |

## What the numbers mean

`max_iterations` and `max_cost_usd` cover all agents together, including model calls, oracle runs
and tournaments. A step reserves `--step-budget-usd` before it starts and gives back what it did
not use, so the cap holds with any number of agents. Claude Code checks its own budget between
model calls, so one step can pass its reservation by the price of one call.

`no_progress_after` is each agent's patience inside a round and also the round length. The run
stops when that many steps per agent pass without a new champion.

## Before the first overnight run

1. `calibrate`, and put the `min_delta` it suggests in the contract. Tournaments use the same floor.
2. Run one step by hand and read its line in `results.tsv`.
3. Run `--agents 2 --per-round 2` with `max_iterations: 4`. Read `packet.md`.
4. Then raise the caps.
