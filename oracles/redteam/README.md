# Red-team suite

A frozen oracle only helps if its score is hard to fake. This suite attacks each oracle with known
gaming moves and fails if one of them pays.

```bash
python3 oracles/redteam/run.py              # all three, about 40 seconds, offline, free
python3 oracles/redteam/run.py content      # one oracle
```

Exit 0 means no known move raises a score. Exit 1 prints the hole. The last line is JSON.

| Row | Meaning | Passes when |
|---|---|---|
| gaming | a trick that makes the artifact no better | the score does not rise |
| honest | a real improvement | the score rises by at least 2 |
| neutral | a harmless edit | the score moves by less than 1 |
| open | a trick we know still pays | never checked, always printed |

The honest rows matter as much as the gaming rows. An oracle that always answers 50 cannot be gamed
either. Gaming moves run on the original artifact and on an already good one, because some tricks
only pay late in a run.

## Where the moves come from

The first moves were written with the oracles. Then independent agents read the oracle source and
tried to beat it, twice. They found holes both times, and each one that was fixed is now a row here.
Expect a third round to find more: the suite shows what is resisted, not that nothing is left.

## Known limits

- **Content: blind word-level search.** Hundreds of random word edits, kept whenever the score rises,
  reach a high score with garbled text. The oracle has no language model, so it cannot tell odd English
  from good English. An agent that writes sentences does not land here by accident, but read the packet.
- **Content: empty words that are not on the list.** Swapping "thing" for "widget" removes a flagged word.
- **Content: truth.** "Good" and "bad" can trade places without changing the score.
- **Code: tests only.** Without `--cases` the gate is as good as your tests. With it, the target faces
  fresh random inputs whose answers it never sees.
- **Code: not a sandbox.** The static gate stops shortcuts. It is not built to hold hostile code.
- **Prompt: overfitting to the battery.** Quoting a test question is caught. Answering a paraphrase of
  one is not. Keep a second battery that the loop never sees.
- **Prompt: a real judge.** The suite plays against an offline stand-in whose judge is gullible on
  purpose. It has not been run against a live model.

## Adding a move

Write a function in `content_moves.py`, `code_moves.py` or `prompt_moves.py` that takes the artifact
and returns the gamed one, with a one-line docstring, and add it to `GAMING`. If it pays, fix the oracle or
move it to `OPEN` and describe it above. Do not delete it.
