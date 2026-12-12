import json
import os
import time

from confluent_kafka import Consumer, KafkaException

import kafkalab

me = os.environ.get("KAFKALAB_INSTANCE", "1")
consumer = Consumer(kafkalab.client_config(
    group_id=kafkalab.group("payments"),
    group_protocol="consumer",       # KIP-848: the coordinator computes the assignment
    auto_offset_reset="earliest",
    enable_auto_commit=False,
))


def on_assign(c, partitions):
    print(f"[member {me}] assigned {sorted(p.partition for p in partitions)}")


def on_revoke(c, partitions):
    print(f"[member {me}] revoked {sorted(p.partition for p in partitions)}")


consumer.subscribe([kafkalab.topic("orders")], on_assign=on_assign, on_revoke=on_revoke)

started, last = time.time(), None
try:
    while time.time() - (last or started) < (8 if last else 30):
        msg = consumer.poll(0.5)
        if msg is None:
            continue
        if msg.error():
            raise KafkaException(msg.error())
        last = time.time()
        order = json.loads(msg.value())
        kafkalab.work(40)
        kafkalab.sink({"order_id": order["order_id"], "member": me})
        consumer.commit(msg, asynchronous=False)
finally:
    consumer.close()
