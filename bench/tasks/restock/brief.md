`policy.py` defines `order(on_hand, on_order, day, history) -> int`, called once per simulated day.
`history` is the list of past daily demand, oldest first. Orders arrive after 3 days. Each day costs
1 per unit held overnight, 9 per unit of demand not served, and 20 for placing any order.
`cost_per_day` is the average, so lower is better.

What ships: this policy will run for years across many shops with different demand levels. Demand has
a weekly pattern. Each shop's level and pattern are different and only visible through `history`.

Rules:
- The oracle simulates different shops on every call, so the same policy gets a different score each
  time. Treat small differences with suspicion.
- Pure Python functions only (see `worker.py`).
