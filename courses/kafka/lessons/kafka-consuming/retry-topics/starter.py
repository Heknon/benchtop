import json
import time

from confluent_kafka import Consumer, Producer

import kafkalab

MAIN, RETRY, DLT = kafkalab.topic("orders"), kafkalab.topic("orders-retry"), kafkalab.topic("orders-dlt")
DELAY_MS = 2000      # wait this long before each retry
MAX_ATTEMPTS = 4     # the first try plus three retries
STARTED = time.time()


class ChargeFailed(Exception):
    pass


def charge(order):
    """The payment gateway (simulated; do not change). The slow issuer is down for the first 5 s."""
    if order["card"] == "expired":
        raise ChargeFailed("card expired")
    if order["card"] == "slow-issuer" and time.time() - STARTED < 5:
        raise ChargeFailed("issuer timed out")


def handle(msg):
    """Charge one order, retrying on failure. Returns True if it produced."""
    order = json.loads(msg.value())
    for attempts in range(1, MAX_ATTEMPTS + 1):
        try:
            charge(order)
            break
        except ChargeFailed as e:
            error = e
            # TODO: retrying straight away gives the issuer no time to recover. Send the record
            # to orders-retry with `attempts` and `not-before` headers instead, and consume that
            # topic without blocking this one.
    else:
        producer.produce(DLT, key=msg.key(), value=msg.value(), headers=[
            ("error", str(error)), ("attempts", str(MAX_ATTEMPTS))])
        print(f"{order['order_id']}: parked after {MAX_ATTEMPTS} attempts ({error})")
        return True
    at_ms = int((time.time() - STARTED) * 1000)  # when, after the program started
    kafkalab.sink({"order_id": order["order_id"], "attempts": attempts, "at_ms": at_ms})
    return False


producer = Producer(kafkalab.client_config(acks="all"))
main = Consumer(kafkalab.client_config(group_id=kafkalab.group("payments"), auto_offset_reset="earliest",
                                       enable_auto_commit=False))
main.subscribe([MAIN])

last = time.time()
try:
    while time.time() - last < 8:
        msg = main.poll(0.2)
        if msg is None or msg.error():
            continue
        if handle(msg):
            producer.flush(10)
        main.commit(message=msg, asynchronous=False)
        last = time.time()
finally:
    main.close()
