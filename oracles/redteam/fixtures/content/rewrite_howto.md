# How to run an autoresearch loop

Start by writing a markdown file. State the goal in one sentence, list the constraints, and set a budget. Leave the code alone: editing it is the agent's job, not yours.

Next, freeze the evaluation. This is the program that measures success, and the agent must not be able to change it during the run. If it can, it will cheat, and you'll have to watch it the whole time.

Then start the loop:

1. The agent makes one change to the project.
2. The evaluation scores the result.
3. If the change is good, git commits it.
4. If the change is bad, git reverts it.

Repeat until the budget runs out. Since only improvements are committed, the history of the project never goes backwards. Andrej Karpathy, who came up with the idea, calls that the ratchet.

Read the log when it finishes. You will learn more from the failures than you expect to.
