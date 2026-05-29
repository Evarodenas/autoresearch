# Autoresearch Program — Content Quickstart

> Human writes this. Agent reads it and executes autonomously.

## Goal
Maximize the composite content score of `draft.md` while keeping it a tight,
readable explainer.

## Target Artifact
`draft.md`

## Frozen Evaluation
Built-in content evaluator in `scripts/autoresearch_runner.py` (`--domain content`).
Composite of readability, paragraph rhythm, question density, CTA presence, and
word-count compliance. Run it with:

```bash
python ../../scripts/autoresearch_runner.py --program program.md --baseline-only
```

## Metric
Primary: composite content score (0–100). Higher is better.

## Constraints
- Stay between 300 and 900 words
- Keep it a single coherent explainer about the autoresearch loop
- Don't invent facts about Karpathy's original setup

## Search Space
- Opening hook style (question vs statement vs anecdote)
- Paragraph length and rhythm
- Adding a concrete example
- Adding a clear call to action at the end
- Subheading wording

## Budget
8 experiments per session.

## Agent Behavior Notes
- Start with high-impact structural changes before micro-edits
- Prefer simpler, clearer phrasing
- After every 5 experiments, summarize findings
