# Code Autoresearch Loop

For one Python file that should do the same with less. Read this before the first hypothesis.

## The oracle

```bash
python3 scripts/eval_code.py slug.py --reference slug_original.py --cases cases.py --tests test_slug.py
```

Behaviour is the gate, less code is the score.
`composite` = 100 × R / (R + S), with R the reference's size and S the target's. 50 is the
original's size, 67 is half of it, 0 is a failed gate.

**Size is syntax-tree nodes, not lines.** Comments, docstrings, type annotations, blank lines, short
names and semicolons change nothing, so there is no reason to strip documentation or squeeze the
layout. Long literals, very long names and over-packed statements cost extra.

### Gates

| Gate | What it stops |
|---|---|
| static | new file, process, introspection or `eval` access, code moved to another module, new magic methods, patched imports |
| tests | failing, skipped or missing unittest-style tests, compared with the reference's own run |
| cases | any difference in return values, printed output, errors, changed arguments or public interface |

`cases.py` is the strong gate, and short to write:

```python
def cases(rng):
    for _ in range(200):
        text = "".join(rng.choice("abC 1-_é") for _ in range(rng.randint(0, 40)))
        yield "slugify", [text]
```

The inputs are new on every run and the expected answers come from the reference, in a separate
process. A target that hard-codes answers fails. A failure prints the input that broke it and the
`seed`; pass `--seed` to replay it.

**The oracle refuses to start (exit 2) when the gate is weak:** if the reference fails its own tests, is
not deterministic, or has more than 10% of its statements never executed. Untested code is code a
loop deletes for free. The message lists the statements to cover.

## Contract

```yaml
target: slug.py
oracle:
  command: "python3 eval_code.py {target} --reference slug_original.py --cases cases.py --tests test_slug.py"
  metric: composite
  direction: max
  runs: 1
  min_delta: 0.3
frozen: [eval_code.py, slug_original.py, cases.py, test_slug.py]
```

The size part is deterministic and the gate is pass or fail, so one run is enough. Rare inputs are the
exception: a wrong change can pass one draw. Raise the number of cases rather than `runs`.

## What to try, biggest first

1. Replace a hand-written loop with the standard library: `Counter`, `groupby`, `re`, slices.
2. Delete state: flags, accumulators, copies made only to be returned.
3. Merge branches that do the same thing.
4. Change the data structure, then see which code disappears.
5. Micro-edits last. One conceptual change per experiment.

Keep the target under about 1,000 lines so it fits in one context window. Karpathy's `train.py` is
about 630.

## Limits

- Deliberately strict: error messages, dict types and object sharing must match the reference. If you
  want one of those to change, change the reference first.
- One module that imports only the standard library. Package-relative imports, async functions and
  returned closures are not supported through `cases`.
- `type(x)`, `getattr` and new `__repr__`-style methods are refused unless the reference uses them.
- `--tests` alone accepts whatever the tests do not notice.
- It is a guard against shortcuts, not a sandbox for hostile code.

## Other goals

For speed, bundle size or accessibility, write an oracle with the same shape: a gate that compares
behaviour with a frozen reference, then one number that only improves when the work does.

- **Speed:** time it in the oracle's process, use `runs: 5`, and set `min_delta` from `calibrate`.
- **Web pages:** gate on rendered checks such as Playwright and axe-core, then score transferred bytes.
  Never count `aria-` attributes or tags. Counting presence is how the first version was gamed.

Then attack your oracle before you trust it, as [`oracles/redteam/`](../oracles/redteam/README.md) does.
