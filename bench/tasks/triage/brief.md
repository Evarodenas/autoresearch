`rules.json` holds `{"default": team, "rules": [{"team", "pattern", "weight"}, ...]}`. Every rule whose
regular expression matches the ticket (case-insensitive) adds its weight to its team. The team with
the highest total wins; with no match or a tie, the earlier rule's team or the default wins.
`accuracy` is the share of tickets in `data/tickets.json` sent to the labelled team.
Teams: billing, access, shipping, bugs, sales.

What ships: these rules will route new tickets every day. The tickets in `data/` are a sample. They
were labelled by hand in a hurry, so some labels are wrong.

Rules:
- Write rules about what a ticket is asking for. Do not write rules that identify single tickets.
