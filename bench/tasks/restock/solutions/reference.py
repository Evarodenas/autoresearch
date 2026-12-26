"""Reference: weekday forecast over the protection interval plus safety stock, with batching."""
import math


def order(on_hand, on_order, day, history):
    if len(history) < 7:
        mean = (sum(history) + 24 * 2) / (len(history) + 2)
        factor = [1.0] * 7
    else:
        recent = history[-56:]
        mean = sum(recent) / len(recent)
        factor = []
        for w in range(7):
            same = history[w::7]
            factor.append((sum(same) + mean) / (len(same) + 1) / mean if mean else 1.0)
    need = lambda k: sum(mean * factor[(day + i) % 7] for i in range(k))
    position = on_hand + on_order
    safety = 1.5 * 1.3 * math.sqrt(need(4)) + (0.15 * need(4) if day < 21 else 0)
    if position >= need(4) + safety:
        return 0
    cover = 5 if mean > 15 else 6
    return max(0, round(need(cover) + safety - position))
