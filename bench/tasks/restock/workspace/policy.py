"""Restocking policy. Baseline: refill to 120 whenever stock drops below 40."""


def order(on_hand, on_order, day, history):
    position = on_hand + on_order
    return 120 - position if position < 40 else 0
