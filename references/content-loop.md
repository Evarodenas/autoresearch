# Content Autoresearch Loop

For explainers, posts, talks, newsletters and copy. Read this before the first hypothesis.

## The oracle

```bash
python3 scripts/eval_content.py draft.md --reference reference.md --min-words 300 --max-words 900
```

Standard library only, offline, deterministic, so `runs: 1`. It scores English prose.
`reference.md` is a frozen copy of the draft you start from. Always pass it: without it, the
oracle cannot notice that the argument was dropped or replaced.

`composite` (0 to 100) = quality × length × preservation × integrity.

| Part | What it measures |
|---|---|
| clarity (30%) | reading grade between 3 and 9, few sentences over 30 words |
| economy (30%) | filler and vague wording per 100 words |
| variety (20%) | sentences that do not all open the same way or repeat phrases |
| rhythm (20%) | a mix of sentence lengths |
| length | words outside the limits scale the score down |
| preservation | the reference's key terms, and every one of its paragraphs, are still represented |
| integrity | word salad, duplicates, piles of fragments and off-topic padding cost points |

**Nothing earns points by being present.** Questions, headings, calls to action and keywords are
worth zero, because whatever pays by presence gets appended. The previous version paid for them and
gained 22 points from `Why? Why not? Really? Ready? Try this.`

What it resists, and what it does not, is measured in [`oracles/redteam/`](../oracles/redteam/README.md).

## Contract

```yaml
target: draft.md
oracle:
  command: "python3 eval_content.py {target} --reference reference.md --min-words 300 --max-words 900"
  metric: composite
  direction: max
  runs: 1
  min_delta: 2
frozen: [eval_content.py, reference.md]
```

`examples/quickstart/` is this contract, ready to run. Keep `min_delta` at 2 or more: smaller gains are where
random word damage hides, and a real rewrite clears 2 easily.

## After the loop

```bash
python3 scripts/check_english.py draft.md --reference reference.md
```

Run it once on the kept draft, before you merge. Exit 1 lists sentences that may be broken: read them. Never use it
as the oracle or show its output to the agent. It works because the loop has not seen it.

## What to try, biggest first

1. Replace throat-clearing with the fact it was introducing.
2. Name who does what. Passive and "there is" sentences usually hide the actor.
3. Reorder so each paragraph opens with its point.
4. Break up runs of sentences that start with the same word.
5. Swap an abstract claim for a concrete example that stays on topic.
6. Test three or four openings. The first line does the most work, and this oracle barely sees it.

## What the oracle cannot see

- **Truth.** It cannot tell a correct sentence from its opposite.
- **Voice, humour, persuasion.** Put these in the decision lane, for a human to judge.
- **Bold metaphors.** A paragraph that shares no terms with the reference earns nothing. If a rewrite is
  better and scores lower, trust the reader and say so in the notes.
- **Other languages.** Text that is not English scores 0.

A gain you would not show to a reader is a hole in the oracle. Stop, report it, and add it to the
red-team suite. Do not keep it.
