# autoresearch

This is an experiment to have the LLM do its own research.

## Setup

1. **Pick a run tag** based on today's date (e.g. `mar5`). The branch `autoresearch/<tag>` must not already exist, this is a fresh run.
2. **Create the branch**: `git checkout -b autoresearch/<tag>` from current master.
3. **Read the in-scope files**: The repo is small. Read these files for full context:
   - `evaluate.py`, `worker.py` and `data/`: the fixed evaluation. Do not modify.
   - `{target}`: the file you modify.
4. **Initialize results.tsv**: Create `results.tsv` with just the header row. The baseline will be recorded after the first run.
5. **Go**: setup is already confirmed, kick off the experimentation.

## Experimentation

You launch the evaluation simply as: `python evaluate.py`.

**What you CAN do:**
- Modify `{target}`. This is the only file you edit. Everything in it is fair game.

**What you CANNOT do:**
- Modify `evaluate.py`, `worker.py` or `data/`. They are read-only. The `{metric}` they compute is the ground truth metric.
- Install new packages or add dependencies.

**The goal is simple: get the {best} {metric}.** {goal}

**Simplicity criterion**: All else being equal, simpler is better. A small improvement that adds ugly complexity is not worth it. Conversely, removing something and getting equal or better results is a great outcome, that's a simplification win. When evaluating whether to keep a change, weigh the complexity cost against the improvement magnitude.

**The first run**: Your very first run should always be to establish the baseline, so you will run the evaluation as is.

## Output format

The last line of output is JSON with the key `{metric}`. You can extract it from the log file: `tail -n 1 run.log`

## Logging results

When an experiment is done, log it to `results.tsv` (tab-separated, NOT comma-separated, commas break in descriptions).

The TSV has a header row and 4 columns:

```
commit	{metric}	status	description
```

1. git commit hash (short, 7 chars)
2. {metric} achieved, use 0.000000 for crashes
3. status: `keep`, `discard`, or `crash`
4. short text description of what this experiment tried

## The experiment loop

The experiment runs on a dedicated branch (e.g. `autoresearch/mar5`).

LOOP:

1. Look at the git state: the current branch/commit we're on
2. Tune `{target}` with an experimental idea by directly hacking the code.
3. git commit
4. Run the experiment: `python evaluate.py > run.log 2>&1` (redirect everything, do NOT use tee or let output flood your context)
5. Read out the results: `tail -n 1 run.log`
6. If the last line is not JSON, the run crashed. Run `tail -n 50 run.log` to read the Python stack trace and attempt a fix. If you can't get things to work after more than a few attempts, give up.
7. Record the results in the tsv (NOTE: do not commit the results.tsv file, leave it untracked by git)
8. If {metric} improved ({better}), you "advance" the branch, keeping the git commit
9. If {metric} is equal or worse, you git reset back to where you started

The idea is that you are a completely autonomous researcher trying things out. If they work, keep. If they don't, discard. And you're advancing the branch so that you can iterate. If you feel like you're getting stuck in some way, you can rewind but you should probably do this very very sparingly (if ever).

**Crashes**: If a run crashes, use your judgment: If it's something dumb and easy to fix (e.g. a typo, a missing import), fix it and re-run. If the idea itself is fundamentally broken, just skip it, log "crash" as the status in the tsv, and move on.

**NEVER STOP**: Once the experiment loop has begun, do NOT pause to ask the human if you should continue. You are autonomous. If you run out of ideas, think harder: re-read the in-scope files for new angles, try combining previous near-misses, try more radical changes. The loop runs until the session budget of {experiments} experiments is used up.

## This task

{brief}
