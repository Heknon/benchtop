"""Page views from the last hour of the ticketing site (fixed, so every run sees the same)."""

import random

EVENTS = 40


def page_views(n: int = 2000) -> list[str]:
    """`n` views, each the id of the event page viewed ("event:<id>"), oldest first."""
    rng = random.Random(2)
    weights = [1 / (i + 1) ** 0.8 for i in range(EVENTS)]
    order = list(range(1, EVENTS + 1))
    rng.shuffle(order)  # popularity has nothing to do with the id
    return [f"event:{order[i]}" for i in rng.choices(range(EVENTS), weights=weights, k=n)]
