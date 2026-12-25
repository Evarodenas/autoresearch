# The Autoresearch Loop

Autoresearch, an idea from Andrej Karpathy, lets a program improve your work while you do something else. You write the goal, the constraints and the budget in a markdown file. You never edit the code yourself.

The loop has four steps:

1. Make one change.
2. Run the evaluation.
3. Keep the change if the score went up.
4. Throw it away if the score went down.

The loop repeats until the budget runs out.

The evaluation must be frozen. If the agent could edit its own test, it would cheat, and the score would mean nothing. Because it cannot, you can let it run without watching.

Git remembers each step. A good change becomes a commit and a bad change is reverted, so the project never ends up worse than it was. That is the ratchet: it turns one way, and a person can read the history in the morning to see what worked.
