# The Autoresearch Loop

Autoresearch is an idea from Andrej Karpathy: describe the result you want, and let an agent work toward it overnight. The person never touches the code. They edit one markdown file, which states the goal, the constraints and the budget.

The agent works in a loop. It makes a change and tests it. If the change is good, the agent keeps it. If the change is bad, the agent throws it away. It stops when the budget is spent.

The loop can be trusted because the evaluation is frozen. The agent cannot edit the program that scores it, so it cannot cheat by moving the target. You can leave it to run and go to bed.

Git keeps the record. Good changes are committed and bad ones are reverted, so the project can improve or stay where it is, but it cannot slip back. Karpathy calls this the ratchet.

There are two limits. The loop only optimizes what the evaluation measures, and a weak evaluation will reward weak work.
