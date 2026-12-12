# commits asynchronously in on_revoke: the commit may not land before the partitions move, so records are reprocessed
import json
import time

from confluent_kafka import Consumer, KafkaException

import kafkalab

consumer = Consumer(kafkalab.client_config(
    group_id=kafkalab.group("payments"),
    auto_offset_reset="earliest",
    enable_auto_commit=False,
    partition_assignment_strategy="range",
))
since_commit = 0


def on_revoke(c, partitions):
    """Called before these partitions go to another member: commit what was processed."""
    global since_commit
    if since_commit:
        c.commit(asynchronous=True)
        since_commit = 0
    print(f"revoked {[p.partition for p in partitions]}")


def on_assign(c, partitions):
    print(f"assigned {[p.partition for p in partitions]}")


consumer.subscribe([kafkalab.topic("orders")], on_assign=on_assign, on_revoke=on_revoke)

started, last = time.time(), None
try:
    while time.time() - (last or started) < (10 if last else 30):
        msg = consumer.poll(0.5)
        if msg is None:
            continue
        if msg.error():
            raise KafkaException(msg.error())
        last = time.time()
        order = json.loads(msg.value())
        kafkalab.work(20)
        kafkalab.sink({"order_id": order["order_id"]})
        since_commit += 1
        if since_commit >= 200:  # commit in batches: one round trip per 200 records
            consumer.commit(asynchronous=False)
            since_commit = 0
finally:
    consumer.close()
