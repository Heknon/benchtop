"""Today's traffic and voucher codes (fixed, so every run sees the same)."""

import random


def visits() -> list[str]:
    """150,000 page views by 100,000 distinct visitors, in arrival order."""
    rng = random.Random(11)
    ids = [f"visitor-{n}" for n in range(100_000)]
    views = ids + rng.choices(ids, k=50_000)
    rng.shuffle(views)
    return views


def issued_codes() -> list[str]:
    """The 10,000 voucher codes printed on this month's tickets."""
    rng = random.Random(12)
    return [f"V{rng.randrange(10**9):09d}" for _ in range(10_000)]


def codes_to_check() -> tuple[list[str], list[str]]:
    """2,000 codes customers typed that were issued, and 2,000 that were not."""
    issued = issued_codes()
    rng = random.Random(13)
    real = rng.sample(issued, 2_000)
    seen = set(issued)
    fake = []
    while len(fake) < 2_000:
        c = f"V{rng.randrange(10**9):09d}"
        if c not in seen:
            fake.append(c)
    return real, fake
