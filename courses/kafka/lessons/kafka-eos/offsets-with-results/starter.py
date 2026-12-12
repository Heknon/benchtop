import json

from confluent_kafka import Consumer

import kafkalab

TOPIC = kafkalab.topic("orders")

consumer = Consumer(kafkalab.client_config(
    group_id=kafkalab.group("billing"),
    auto_offset_reset="earliest",
    enable_auto_commit=False,
))
consumer.subscribe([TOPIC])

idle, since_commit = 0, 0
try:
    while idle < 10:
        msg = consumer.poll(0.5)
        if msg is None:
            idle += 1
            continue
        if msg.error():
            raise RuntimeError(msg.error())
        idle = 0
        order = json.loads(msg.value())
        kafkalab.work(15)
        kafkalab.sink({"order_id": order["order_id"], "total": order["total"]})
        # TODO: the row and this commit are two separate writes; a crash between them repeats
        # rows. Store the position with the row instead, and start from it on assignment.
        since_commit += 1
        if since_commit >= 50:
            consumer.commit(asynchronous=False)
            since_commit = 0
    consumer.commit(asynchronous=False)
finally:
    consumer.close()
