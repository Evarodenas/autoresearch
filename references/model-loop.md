# Model and Configuration Autoresearch Loop

For scoring weights, thresholds, forecasting parameters and pipeline configs: anything you can
backtest. Read this before the first hypothesis.

## The oracle

There is no built-in one, because the backtest is yours. Copy this shape:

```python
#!/usr/bin/env python3
"""eval_model.py: frozen backtest. Prints one JSON line."""
import json
import statistics
import sys

from my_pipeline import predict  # frozen too: list it in `frozen:`

config = json.load(open(sys.argv[1]))
cases = json.load(open(sys.argv[2]))
errors = [abs(predict(config, c["inputs"]) - c["actual"]) for c in cases]
scale = statistics.median(abs(c["actual"]) for c in cases) or 1.0
print(json.dumps({"error": statistics.mean(errors) / scale, "worst": max(errors) / scale, "cost_usd": 0.0}))
```

```yaml
target: config.json
oracle:
  command: "python3 eval_model.py {target} validation.json"
  metric: error
  direction: min
  runs: 1
  min_delta: 0.005
frozen: [eval_model.py, my_pipeline.py, validation.json]
```

## Three splits, not two

1. **Train**: whatever fits the parameters, if anything does.
2. **Validation**: what the oracle scores. The loop overfits it, slowly and surely.
3. **Holdout**: outside the repo the agent works in. Score the final config on it once. If its gain is
   under half the validation gain, treat the run as overfit.

Split by time when the data has time in it, and by customer or group when rows are related. A
random split leaks both.

## How this kind of oracle gets gamed

- Predicting the mean looks good on average error. Report the worst case, and compare with a naive baseline.
- Dropping hard cases. The oracle must fail when the number of predictions is not the number of cases.
- Extreme parameters that fit one odd period. Refuse values outside the ranges you can defend.
- Reading the answers. The code under test must not receive `actual`, or any field derived from it.

Write these as moves and run them against your oracle first, as
[`oracles/redteam/`](../oracles/redteam/README.md) does for the built-in ones.

## What to try, biggest first

1. The form of the model: linear or decaying, additive or multiplicative.
2. Which inputs it uses. Removing one that does not matter is a win: `--tie-keep "one input fewer"`.
3. Estimation windows and decay rates. Find the direction first, then binary-search the value.
4. Thresholds last. They are the easiest thing to overfit.

A change you cannot explain is a change to distrust, however well it scores.
