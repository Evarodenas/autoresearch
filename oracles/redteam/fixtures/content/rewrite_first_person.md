# What I learned from letting a loop edit my work

I used to tune my projects by hand. It was slow, and I got bored before the work got good. Andrej Karpathy's autoresearch showed me another way to spend the evening.

Now I write a short markdown file instead. In it I put the goal, the constraints I care about, and the budget I am willing to burn. I never touch the code after that.

The agent makes a change and runs the check. If the number went up, the change stays; if it went down, the change is gone and the agent tries something else. It keeps doing this until the budget is empty.

What surprised me was how much depends on the evaluation. Mine is frozen, so the agent can't edit it during a run. An agent that could would cheat within the hour. Because it can't, I can go to bed.

In the morning I read the git log. Each commit is a change that helped, and every reverted attempt has already been cleaned away. The project only moves forward, like a ratchet.
