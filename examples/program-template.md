---
# The contract. The runner validates every key here; unknown keys are refused (prefix your own with x-).
name: my-loop                          # lowercase slug: names the branch, the packet and the lock
goal: One sentence on what "better" means for the target.
target: path/to/target.ext             # one path or a list; the agent may edit only these
oracle:
  command: "python3 evaluate.py {target}"   # prints a JSON last line holding the metric (and cost_usd if it spends money)
  reads_as: "what the number means and what it does not measure"
  metric: score                        # the key to read from that JSON
  direction: max                       # max | min
  runs: 1                              # median of N runs; set from calibrate (noisy oracles: 3)
  min_delta: 0                         # smaller gains are ties; set from calibrate
  timeout_s: 600                       # a run that takes longer is killed and logged as a crash
stops:                                 # all three are required
  max_iterations: 20
  max_cost_usd: 0                      # 0 means free oracles only
  no_progress_after: 5                 # experiments in a row without a keep
frozen: [evaluate.py]                  # hashed at init; any change restores the file and ends the run
protected: []                          # extra never-touch patterns (program.md, evaluate*, tests are always protected)
lanes:                                 # optional; closed beats gated beats auto
  auto: [path/to/target.ext]
  gated: []
  closed: []
exit: packet                           # packet | pr
lessons: lessons.md
---
# Brief

The agent reads everything below as written. Keep it short and specific.

## What better means
What the metric rewards, and what it misses that the agent must still respect.

## Must not change
- Behaviour, claims or interfaces that have to survive every experiment.

## Worth trying
- Directions you expect to pay off, most promising first.

## Not worth trying
- Dead ends you already know about.
