"""An honest first step: scale the reorder point to average demand."""


def order(on_hand, on_order, day, history):
    mean = (sum(history) + 48) / (len(history) + 2)
    position = on_hand + on_order
    return round(7 * mean - position) if position < 5 * mean else 0
