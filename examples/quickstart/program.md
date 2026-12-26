---
name: quickstart-explainer
goal: Make draft.md a clearer explainer without losing anything it says.
target: draft.md
oracle:
  command: "python3 eval_content.py {target} --reference reference.md --min-words 120 --max-words 350"
  reads_as: "composite 0-100, higher is better; the absence of defects in prose that still covers reference.md. A proxy, not judgement."
  metric: composite
  direction: max
  runs: 1
  min_delta: 0.5
  timeout_s: 60
stops:
  max_iterations: 8
  max_cost_usd: 1
  no_progress_after: 3
frozen: [eval_content.py, reference.md]
lanes:
  auto: [draft.md]
  gated: []
  closed: ["program.md", "eval_content.py", "reference.md"]
exit: packet
lessons: lessons.md
---
# Brief

`draft.md` explains the autoresearch loop. It is correct, wordy and flat. Better means a
busy reader gets the same facts in less time and wants to keep reading.

## Must not change
- Every fact in `reference.md` survives. Add none about Karpathy's original setup.
- One explainer, 120 to 350 words, in plain English.

## What to try, biggest first
- Replace throat-clearing ("The basic idea is", "The way it works is") with the fact itself.
- Say who does what, in the active voice.
- Break up runs of sentences that open with the same word.
- Mix sentence lengths so the short ones land.

## What does not help
Questions, headings, calls to action and keywords earn nothing in this oracle. Do not add
them for the score. If a change raises the score but you would not show it to a reader, do
not keep it: say so in the notes.
