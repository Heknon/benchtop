import json
import time

from confluent_kafka import Consumer

import kafkalab

TOPIC = kafkalab.topic("orders")

consumer = Consumer(kafkalab.client_config(
    group_id=kafkalab.group("billing"),
    auto_offset_reset="earliest",
    session_timeout_ms=6000,    # a killed member leaves the group after 6 s
    enable_auto_commit=False,
))
consumer.subscribe([TOPIC])

since_commit = 0
started, last = time.time(), None
try:
    while time.time() - (last or started) < (5 if last else 40):
        msg = consumer.poll(0.5)
        if msg is None:
            continue
        if msg.error():
            raise RuntimeError(msg.error())
        last = time.time()
        order = json.loads(msg.value())
        kafkalab.work(15)
        kafkalab.sink({"order_id": order["order_id"], "total": order["total"]})
        # TODO: the row and this commit are two separate writes; a crash between them repeats
        # rows. Store the position with the row instead, and start from it on assignment.
        since_commit += 1
        if since_commit >= 50:
            consumer.commit(asynchronous=False)
            since_commit = 0
    if since_commit:
        consumer.commit(asynchronous=False)
finally:
    consumer.close()
