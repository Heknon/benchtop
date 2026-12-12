"""The confirmation-email sender. Don't change this file."""

import time


class BadAddress(Exception):
    """The mail provider rejects this order's address. Retrying will never help."""


def send(r, order_id: str) -> None:
    time.sleep(0.005)
    if order_id == "order-33":
        raise BadAddress(f"{order_id}: mailbox does not exist")
    r.incr("mailer:sends")
    r.sadd("mailer:orders", order_id)
