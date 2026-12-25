# The Autoresearch Loop

Autoresearch is a way of optimizing things. The basic idea is that a person
writes down what they want and then a program tries to make it happen. It is
based on an idea from Andrej Karpathy. The person does not edit the code that
does the work. Instead the person edits a markdown file that describes the goal
and the constraints and the budget and so on.

The way it works is there is a loop. The loop does the same thing over and over.
First it makes a change. Then it checks if the change is good. If the change is
good it keeps it. If the change is bad it throws it away. This keeps going until
the budget runs out.

The reason this works is because there is a frozen evaluation. The frozen
evaluation is a thing that measures success and it cannot be changed during the
run. Because it cannot be changed the agent cannot cheat. This is important
because it means you can let the thing run on its own without watching it the
whole time.

Git is used to remember everything. Every good change becomes a commit. Every
bad change gets reverted. So the history of the project only goes up and never
goes down. That is the ratchet.

This is a draft that is intentionally mediocre so you have something to optimize.
