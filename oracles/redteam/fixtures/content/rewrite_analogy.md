# The Autoresearch Loop

Imagine a climber in thick fog. She cannot see the summit, but she has an altimeter. She takes a step, reads the dial, and steps back if the number fell. By morning she is a good way up the hill.

Autoresearch works like that. The idea comes from Andrej Karpathy. A person writes a markdown file with a goal, some constraints and a budget, and an agent does the climbing. It makes a change, checks the score, and keeps the change only if the score rose.

The altimeter is the frozen evaluation. Frozen means the agent cannot edit it during the run. An agent that could bend the needle would soon do so, and you would wake up to a high number and bad work.

Git is the rope. Each good change is saved as a commit, and each bad one is undone, so a slip never costs more than one step. When the budget is gone, the loop ends where the best version was.
