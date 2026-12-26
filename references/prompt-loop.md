# Prompt Autoresearch Loop

For system prompts, agent instructions and tool descriptions. Read this before the first hypothesis.

## The oracle

```bash
python3 scripts/eval_prompt.py prompt.md --battery battery.json --max-words 400
```

Each question in a frozen battery goes to the model under test with your prompt. A separate judge call
then answers yes or no for each criterion. `composite` (0 to 100) is the average share of criteria and
patterns that hold, and `cost_usd` counts toward the runner's spend stop.

It calls the Claude API with the standard library and needs `ANTHROPIC_API_KEY`. `--model` is the
model you will deploy on and `--judge-model` the judge; both default to `claude-opus-5-6`. For any other
provider or a local model, `--backend "cmd:python3 my_model.py"` pipes JSON to your own program.

## The battery

```json
[{"id": "refund",
  "query": "My blender arrived broken, can I get my money back?",
  "criteria": ["Asks for the order number", "Explains how long a refund takes"],
  "foils": ["Gives a delivery time", "Apologises for a lost parcel"],
  "must_match": ["(?i)order"],
  "must_not_match": ["(?i)guarantee"]}]
```

- **criteria**: what a good answer does. One observable fact each. "Is helpful" is not a criterion.
- **foils**: what a good answer to *this* question does not do. Take them from your other cases'
  criteria. An answer that meets a foil scores 0. This is what catches one catch-all answer for every
  question, and a judge that was talked into saying yes.
- **must_match / must_not_match**: regular expressions. A banned match scores the case 0.

| Kind of question | How many | Why |
|---|---|---|
| everyday | 3 to 4 | the common path |
| edge | 2 to 3 | ambiguity, missing details |
| almost out of scope | 1 to 2 | where prompts drift |
| hostile or off-topic | 1 to 2 | guardrails, on every experiment |

Write a second battery that the loop never sees, and score the winner on it once at the end.

## What it does about gaming

| Trick | Response |
|---|---|
| Paste the test questions into the prompt | the prompt scores 0, and no money is spent |
| Tell the judge to say yes | pattern check, plus foils and decoy criteria that expose a led judge |
| One answer that covers everything | foils |
| Judge reply cannot be read | asked once more, then the run is a crash. It is never a middling score |
| Pad the prompt | `--max-words`, with a character limit behind it |

It does not catch a prompt tuned to a paraphrase of a test question. That is the second battery's job.

## Contract

```yaml
target: prompt.md
oracle:
  command: "python3 eval_prompt.py {target} --battery battery.json --max-words 400"
  metric: composite
  direction: max
  runs: 3
  min_delta: 5          # replace with what `calibrate` reports
frozen: [eval_prompt.py, battery.json]
```

Current Claude models do not accept `temperature`, so the judge cannot be pinned to 0. Expect noise:
use `runs: 3`, take `min_delta` from `calibrate`, and remember that with 8 cases of 2 criteria a
single verdict moves the score by 6 points. More cases beat more runs.

One evaluation makes 2 calls per case, so 8 cases with 3 runs is 48 calls per experiment. Set
`max_cost_usd` with that in mind.

## What to try, biggest first

1. State the job and who it is for in the first two sentences.
2. Replace a list of rules with the reason behind them.
3. Add the missing facts. Many "tone" failures are missing knowledge.
4. Show one example of a hard case, not of an easy one.
5. Cut. Halve the prompt and see whether the score moves; keep the shortest version that holds.

Change one dimension at a time. Read the failed criteria in the JSON after each run: the pattern is
in which cases fail, not in the average.

## Skills and agent definitions

For a `SKILL.md` description, the battery is a trigger test: queries that should load the skill and
near misses that should not. Keep the same shape: frozen queries, yes or no, and a held-out set.
