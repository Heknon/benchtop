"""The confirmation-email sender. Don't change this file."""

import time


def send(r, order_id: str) -> None:
    """Send the confirmation for one order (and record it, so the lesson can count)."""
    time.sleep(0.005)
    r.incr("mailer:sends")
    r.sadd("mailer:orders", order_id)
