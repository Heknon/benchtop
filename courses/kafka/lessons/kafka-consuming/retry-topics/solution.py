import json
import time

from confluent_kafka import Consumer, Producer, TopicPartition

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


def header(msg, name, default=None):
    for k, v in msg.headers() or []:
        if k == name:
            return v.decode()
    return default


def handle(msg, attempts):
    """Charge one order. On failure, schedule a retry or park it. Returns True if it produced."""
    order = json.loads(msg.value())
    try:
        charge(order)
    except ChargeFailed as e:
        if attempts >= MAX_ATTEMPTS:
            producer.produce(DLT, key=msg.key(), value=msg.value(), headers=[
                ("error", str(e)), ("attempts", str(attempts))])
            print(f"{order['order_id']}: parked after {attempts} attempts ({e})")
        else:
            not_before = int(time.time() * 1000) + DELAY_MS
            producer.produce(RETRY, key=msg.key(), value=msg.value(), headers=[
                ("attempts", str(attempts + 1)), ("not-before", str(not_before)), ("error", str(e))])
        return True
    at_ms = int((time.time() - STARTED) * 1000)  # when, after the program started
    kafkalab.sink({"order_id": order["order_id"], "attempts": attempts, "at_ms": at_ms})
    return False


def consumer_for(group, topic):
    c = Consumer(kafkalab.client_config(group_id=kafkalab.group(group), auto_offset_reset="earliest",
                                        enable_auto_commit=False))
    c.subscribe([topic])
    return c


producer = Producer(kafkalab.client_config(acks="all"))
main = consumer_for("payments", MAIN)
retry = consumer_for("payments-retry", RETRY)
paused_until = {}   # retry partition -> epoch ms at which its head record is due

last = time.time()
try:
    while time.time() - last < 8:
        # The main topic never waits for retries.
        batch = [m for m in main.consume(100, 0.1) if not m.error()]
        if batch:
            last = time.time()
            if any([handle(m, 1) for m in batch]):
                producer.flush(10)  # retries and parked records are written before we commit
            main.commit(asynchronous=False)

        now = int(time.time() * 1000)
        for tp, due in list(paused_until.items()):
            if now >= due:
                retry.resume([tp])
                del paused_until[tp]
        msg = retry.poll(0 if batch else 0.1)
        if msg is None or msg.error():
            if paused_until:
                last = time.time()
            continue
        last = time.time()
        due = int(header(msg, "not-before", "0"))
        if now < due:
            # Not due yet: rewind to this record and stop fetching the partition until it is.
            tp = TopicPartition(msg.topic(), msg.partition(), msg.offset())
            retry.seek(tp)
            retry.pause([tp])
            paused_until[tp] = due
            continue
        if handle(msg, int(header(msg, "attempts", "2"))):
            producer.flush(10)
        retry.commit(message=msg, asynchronous=False)
finally:
    main.close()
    retry.close()
