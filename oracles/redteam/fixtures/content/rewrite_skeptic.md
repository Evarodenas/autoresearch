# Why autoresearch isn't as reckless as it sounds

Letting a program rewrite your project while you sleep sounds like a bad idea. Usually it would be. Andrej Karpathy's version holds up because of what the program is not allowed to do.

It may not touch the evaluation. Success is measured by a script that stays frozen during the run, so the agent cannot cheat by moving the goalposts. Whatever it gains, it has to earn.

It may not keep a failure either. The loop makes a change, checks it, and throws it away unless the result is good. Git enforces this: a commit for each win, a revert for each loss. History can only go up, which is where the name "ratchet" comes from.

And it may not run forever. The person in charge writes a markdown file that sets the goal, the constraints and the budget. They don't edit the code themselves. When the budget runs out, the loop is over.

With those three limits in place, you can stop watching.
