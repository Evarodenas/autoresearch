# Human Review Dashboard

The review phase is where the human inspects autoresearch results, discusses
findings with Claude, and decides next steps. This is NOT optional — Karpathy
himself reviews all results before accepting them.

## When to Generate the Review

Generate the review dashboard:
- After every batch of experiments (the budget in program.md is exhausted)
- When the user asks to see results ("show me what happened", "how's it going")
- After every 5 experiments as a checkpoint
- Before deciding whether to continue, branch, or stop

## Two Ways to Review

### Option 1: Inline Artifact (when your runtime can render React/HTML in-chat)

Generate a React artifact directly in the conversation. This keeps everything
in the chat flow so the user can immediately discuss any experiment.

When generating the review artifact, include ALL of this data:
- Full results.tsv parsed as JSON
- Computed stats (total, kept, discarded, hit rate, baseline, best, improvement %)
- The metric progression as a time series
- Each experiment with: id, hypothesis, metric before/after, delta, outcome, notes

The artifact should render:
1. **Stats summary bar** — experiments run, kept, hit rate, baseline → best, improvement %
2. **Metric progression chart** — X axis = experiment #, Y axis = running best metric.
   Color dots: green = keep, orange = discard, red = error.
3. **Top improvements** — ranked by absolute delta, showing hypothesis and delta
4. **Experiment cards** — filterable by outcome (all / keep / discard / error),
   each showing hypothesis, metrics, delta, duration, and expandable notes
5. **Discussion prompts** — suggested questions the user can ask about the results

Use a charting lib (e.g. Recharts) and a dark theme. If your chat runtime
supports a callback for sending a follow-up prompt, wire experiment cards so a
click asks the agent to explain that experiment.

#### Artifact Template (React/JSX)

```jsx
// Key structure for the review artifact:
import { useState } from "react";
import { LineChart, Line, XAxis, YAxis, Tooltip, ResponsiveContainer, Dot } from "recharts";

const RESULTS = [/* paste results.tsv as JSON */];
const STATS = {/* computed stats */};

// Chart data: running best metric
const chartData = RESULTS.map((r, i) => {
  // Track running best
  return { experiment: i + 1, metric: runningBest, outcome: r.outcome };
});

// Custom dot: green for keep, orange for discard, red for error
const CustomDot = ({ cx, cy, payload }) => {
  const color = payload.outcome === 'keep' ? '#22c55e'
    : payload.outcome === 'error' ? '#ef4444' : '#f97316';
  return <circle cx={cx} cy={cy} r={payload.outcome === 'keep' ? 5 : 3} fill={color} />;
};

// Experiment card with sendPrompt integration
const ExperimentCard = ({ r }) => (
  <div onClick={() => sendPrompt(`Explain experiment #${r.id}: "${r.hypothesis}" — it ${r.outcome === 'keep' ? 'improved' : 'was discarded'}. Why? What does this tell us?`)}>
    {/* card content */}
  </div>
);
```

#### What `sendPrompt()` enables

When the user clicks an experiment card, it sends a message to Claude like:
> "Explain experiment #7: 'reducing init scale from 1.0 to 0.68' — it improved
> the metric by +0.012. Why did this work? What should we try next based on this?"

This creates a seamless review → discussion → next action flow.

### Option 2: Static HTML File

For reviewing outside the conversation, or when results need to be shared.

Run the script:
```bash
python scripts/generate_review.py <workspace-path>
```

This generates a self-contained `review.html` with:
- No external dependencies (all CSS/JS inline)
- Interactive chart, filterable cards, expandable notes
- Can be opened in any browser, shared via email, archived

Write it anywhere with `--static`:
```bash
python scripts/generate_review.py <workspace-path> --static <output-path>/review.html
```

Then present the file to the user.

## What the Review Should Cover

### For Each Experiment:

| Field | What to show | Why it matters |
|---|---|---|
| **Hypothesis** | The specific prediction | Was the reasoning sound? |
| **Metric before/after** | Raw numbers | How big was the effect? |
| **Delta** | Change amount | Is this noise or signal? |
| **Outcome** | keep / discard / error | What happened? |
| **Duration** | Seconds | Was budget used efficiently? |
| **Notes** | Agent's reasoning | Explainability — WHY did this work or fail? |

### Summary Analysis:

After showing the data, Claude should provide:

1. **Pattern analysis** — what types of changes tend to work? What doesn't?
   "Structural changes (experiments #2, #5, #8) had a 60% hit rate while
   micro-optimizations (#3, #4, #6) had 0%. This suggests we should focus
   on architecture-level hypotheses."

2. **Anomaly flagging** — anything surprising or suspicious?
   "Experiment #11 showed the largest improvement but the hypothesis was
   just changing the random seed. This might indicate noise rather than
   a real improvement. Consider re-running with a different seed to verify."

3. **Overfitting check** — for prompt/model optimization:
   "The test battery score improved by 15% but all gains came from the
   adversarial queries. Happy-path scores are flat. The prompt may be
   overfitting to edge cases at the expense of core functionality."

4. **Next batch recommendations** — based on patterns:
   "Based on what worked: try binary-searching init scale between 0.65-0.70.
   Based on what failed: stop trying CSS-only animations — the eval penalizes
   increased file size more than it rewards visual polish."

5. **Decision prompts** — help the user decide:
   "Should we: (a) run another batch in the same direction, (b) branch into
   two competing approaches, (c) update program.md based on what we learned,
   or (d) stop and ship the current best?"

## Exporting the Review

When the user wants the review in a specific format, export to whatever your
runtime supports — a formal Word report with charts, a slide deck of the top
findings, a spreadsheet of `results.tsv` with charts, or an archival PDF.

When the user wants to continue:
- Updating program.md based on review findings → human edits, agent re-reads
- Starting a new batch → autoresearch picks up from current best
- Branching → git checkout -b, parallel experiments

## Review Cadence

| Situation | When to review |
|---|---|
| Short session (5-10 experiments) | Review at end |
| Medium session (10-20 experiments) | Review at 10, then at end |
| Long session (20+ experiments) | Review every 10 experiments |
| Overnight run | Review next morning with full dashboard |
| User checks in | Immediate review of current state |
