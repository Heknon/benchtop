"""What the notifier does with each order event. Don't change this file."""


def notify(r, order_id: str) -> None:
    """Push a "your tickets are ready" notification (and record it, so the lesson can count)."""
    r.sadd("notified", order_id)
    r.incr("notifications:sent")
