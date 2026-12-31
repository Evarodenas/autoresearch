# Environments

Where the loop can run, what stops an agent from cheating in each place, and how the parallel
mode works.

## Pick a mode

| Where you are | Run | Shell for the agent | What holds the line |
|---|---|---|---|
| Claude Code, you are watching | the runner's `eval` from the chat | yes | guard hook, runner |
| Headless, one agent | `scripts/autoresearch_step.py` | no | no shell, guard hook, runner |
| Headless, many agents | `scripts/orchestrate.py` | no | the same, plus the tournament |
| Another agent CLI | either script with `--agent-cmd` | up to you | runner, tournament |

Headless Claude Code needs a signed-in `claude` on the machine, or `ANTHROPIC_API_KEY`. Inside a
Claude cloud session the nested `claude` is not signed in; add the key to the environment first.
Python 3.9 or later on Linux or macOS. Windows needs WSL, because the board uses `flock`.

## Three layers against cheating

1. **No shell.** The headless agent gets Read, Grep, Glob, Edit and Write. It cannot run the
   oracle, git or a script, so it cannot fish for a lucky score. The step calls `eval` once.
2. **The guard hook.** `hooks/loop-guard.sh` refuses edits outside `lanes.auto` before they happen,
   and tells the agent why. It resolves symlinks first. If the hook itself fails, the call is
   refused.
3. **The runner.** It hashes the frozen files before every `eval`, and undoes anything outside the
   lanes. This layer does not depend on the agent or on the hook.

With a shell, layer 2 is a seat belt and not a wall: it catches `git commit`, `rm`, `sed -i`,
redirects and their common disguises, but a script the agent writes to `/tmp` and runs can do
anything. Layer 3 is what you rely on there.

### The hook in an interactive session

`.claude/settings.json` in the repo being optimised:

```json
{
  "hooks": {
    "PreToolUse": [{
      "matcher": "*",
      "hooks": [{
        "type": "command",
        "command": "bash /abs/path/to/autoresearch/hooks/loop-guard.sh",
        "timeout": 20,
        "onFailure": "block"
      }]
    }]
  }
}
```

It reads `state/guard.json`, which `init` writes. With no such file above the working directory it
allows everything, so it is safe to install for all projects. Keep `onFailure`: without it Claude
Code runs the tool when a hook crashes.

## Parallel mode

```
            autoresearch/<tag>  (the champion)
                   |
   +---------+-----+---+---------+        one worktree and one runner session each
   a1        a2        a3        a4
   |         |         |         |        propose > claim > edit > eval, until the round is used up
   +---------+----+----+---------+
                  |                       board: claims, outcomes, lessons, money
             tournament                   re-measure > confirm the best > graft the rest
                  |
            autoresearch/<tag>  (next champion, or unchanged)
```

**Claims.** An agent proposes several ideas. The harness takes the first one that nobody is
running or has measured, under a lock, before any edit. Ideas match on shared words, but not when a
number or a direction differs: "dropout 0.1" and "dropout 0.2" are two experiments. Rewording that
shares few words is caught by place instead: each idea names the lines it would change, and an agent
gets its best idea whose lines nobody else is changing. That also leaves the tournament changes it can
merge. When every idea overlaps, the one that overlaps least is used.

**Roles.** Every second agent is told to look where the others are not. The rest refine.

**The tournament.** Scores from the agents' own logs are not trusted, because the best of several
noisy scores is flattered by luck. Each branch head is measured again beside the champion in a
worktree no agent has touched, with `runs` runs each, interleaved. The best must then beat the
champion by `min_delta` a second time. After that, the other agents' kept commits are
cherry-picked on top, and each stays only if it adds another `min_delta`. A kept idea that conflicts
goes back on the board, marked as worth redoing.

**When it does not help.** Parallel agents save time, not money: they spend the same budget sooner,
and learn from each other only as results land. Use one agent when each idea depends on the last
result, when the oracle already uses every core or the only GPU, or when the target is one small
file where every change touches the same lines and few grafts will merge.

## Other agents

`--agent-cmd "my-agent --flags"` runs any command in the worktree, twice per step. The prompt comes
on stdin, `AUTORESEARCH_PHASE` is `propose` or `edit`, and the last stdout line is JSON:

```json
{"hypotheses": [{"change": "Cut the opening line", "why": "...", "file": "draft.md", "first_line": 3, "last_line": 3}], "cost_usd": 0.04}
{"notes": "what changed", "cost_usd": 0.11}
```

A hypothesis may also be a plain string; then nothing keeps two agents off the same lines.
The runner and the tournament apply as usual. The guard hook and the missing shell do not: they
are Claude Code features, so give that agent its own limits. Report `cost_usd` honestly, because
the cap counts it.
