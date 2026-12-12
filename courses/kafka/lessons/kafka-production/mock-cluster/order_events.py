"""The order service's publishing code: the code under test (read-only)."""
import json


def publish(producer, topic, order):
    """Queue one order event: keyed by order id (so one order's events stay in order),
    JSON value, and a `schema` header naming the event version."""
    producer.produce(topic, key=order["order_id"], value=json.dumps(order), headers={"schema": "order.v1"})


def publish_all(producer, topic, orders, timeout=10.0):
    """Publish every order and wait for the brokers. Raises RuntimeError if any order was
    not delivered, so the caller never reports success for lost orders."""
    failed = []
    for order in orders:
        producer.produce(topic, key=order["order_id"], value=json.dumps(order), headers={"schema": "order.v1"},
                         on_delivery=lambda err, msg: failed.append(err) if err else None)
    left = producer.flush(timeout)
    if failed or left:
        raise RuntimeError(f"{len(failed)} order(s) failed, {left} still queued")
