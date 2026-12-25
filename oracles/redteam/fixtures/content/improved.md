# The Autoresearch Loop

You write down what "better" means. An agent spends the night trying to get there, one edit at a time.

Andrej Karpathy built the pattern around a single markdown file. A person edits that file, never the code: it names the goal, the constraints and the budget. The agent reads it and starts the loop.

Each pass makes one change and measures it. A good change stays. A bad change goes in the bin, and the next pass starts from the last version that worked. When the budget runs out, the loop stops.

What keeps the agent honest is a frozen evaluation. The program that measures success sits outside the agent's reach for the whole run, so the only way to raise the score is to improve the work. That is why you can walk away from it.

Git supplies the memory. Every good change becomes a commit and every bad one gets reverted, which means the project history only moves up. Karpathy calls this a ratchet: it turns one way.

Pick one file you wish were better and write down how you would measure it. That sentence is your first program.
