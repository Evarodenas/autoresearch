# Model & Configuration Autoresearch Loop

Iterative optimization for analytical models, configuration files, and
data pipelines. Backtesting against validation data with held-out test sets.

## Target Artifacts
- Valuation model parameters (DCF configurations)
- Scoring model weights
- Data pipeline configurations
- API integration configs
- Audience segment definitions

## Frozen Evaluation: Backtesting

```python
#!/usr/bin/env python3
"""evaluate_model.py — Frozen backtesting evaluation."""
import json, sys

def evaluate(config_path, validation_path):
    with open(config_path) as f:
        config = json.load(f)
    with open(validation_path) as f:
        validation_set = json.load(f)

    scores = []
    for case in validation_set:
        predicted = run_model(config, case)
        actual = case["known_outcome"]
        error = abs(predicted - actual) / max(abs(actual), 1e-6)
        scores.append(max(0, 100 - error * 200))

    return {
        "accuracy": round(sum(scores) / len(scores), 1),
        "worst_case": round(min(scores), 1),
        "best_case": round(max(scores), 1),
        "cases_evaluated": len(scores)
    }
```

## Search Space
- Parameter estimation methods (historical vs implied vs survey-based)
- Growth rate models (linear fade, exponential decay, step function)
- Discount rate components and estimation windows
- Terminal value approach (Gordon growth vs exit multiple)
- Sensitivity weighting across scenarios
- Threshold tuning for classification configs
- Decay functions for temporal weighting

## Constraints
- Methodology must be theoretically grounded
- No data leakage in backtests
- Configs must be valid parameter combinations
- Changes must be explainable
- Hold out test set that optimization never sees

## Tips
- Always keep a held-out test set — evaluate on it at the END for overfitting check
- Financial models are prone to overfitting. Keep changes theory-grounded.
- Log reasoning, not just metrics — these notes become your research paper.
- When a change helps one case but hurts another → signal for specialized models
