# English check

`scripts/check_english.py` answers one question after a content loop ends: does the kept draft still read as English?

```bash
python3 scripts/check_english.py draft.md --reference reference.md
```

It runs a small network (167,000 weights, 320 KB, plain Python, offline, about a second) that marks words
out of place. Only sentences that are not in the reference are judged. Exit 1 means: read the listed sentences.

## Why it is not part of the score

Random word edits, kept whenever the score rises, push the content oracle from 68 to 95 or more with garbled text.
We tried the obvious fix first, multiplying this network into the score. It failed:

| 3,000 blind edits, 3 seeds, gains of 2 or more kept | Mediocre draft | Already good draft |
|---|---|---|
| Score without the network | 67.7 to 79 to 86 | 98.7, nothing gained |
| Network inside the score | 63.9 to 74 to 82 | **85.1 to 97 to 99** |

A search that can query the network learns what it misses. Worse, the network's doubts about good sentences
lowered the score of good prose, and garbling was a way to win those points back. A detector the search never sees has neither problem.
So keep it out of the oracle, and do not show its output to the agent.

## What it catches

Measured on seeds and source texts that were not used to choose the limit (8 texts, 2 seeds each, 300 blind edits):

| The loop keeps | Searches that gained | Mean gain | Flagged here |
|---|---|---|---|
| gains of 0.5 or more | 15 of 16 | 12.0 | 8 of 15 |
| gains of 2 or more (`min_delta: 2`) | 10 of 16 | 6.6 | 3 of 10 |

It reliably flags a draft with many damaged sentences. It misses a few damaged sentences in a clean draft, so
`min_delta: 2` and reading the packet still matter. All 7 honest rewrites and both small honest edits pass.
On held-out prose, 0 to 3% of passages are flagged by mistake.

Single sentences, from sources the network never trained on (`build.py measure`):

| Source | Good sentences flagged | 1 random edit caught | 2 edits | 4 edits |
|---|---|---|---|---|
| 5 documentation sets | 1.5 to 3.1% | 31 to 41% | 55 to 65% | 77 to 83% |
| 32 books | 1.1% | 30% | 49% | 74% |

## Where the limit is

Edits chosen to hide from the network still get past it, and 40 minutes of CPU training is all it has had. A
larger network trained on a GPU should catch more single edits. We have not tested how much.

## Rebuilding it

`build.py` downloads the sources, trains and exports; its docstring has the commands. `sources.json` lists every
source: 73 permissively licensed Python packages (documentation only, pinned by hash) and 572 public-domain books from 1905 on.
