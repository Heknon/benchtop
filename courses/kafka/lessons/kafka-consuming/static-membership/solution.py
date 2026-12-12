import json
import os
import time

from confluent_kafka import Consumer, KafkaException

import kafkalab

pod = os.environ.get("KAFKALAB_INSTANCE", "1")   # stands in for the pod name, payments-0, payments-1
consumer = Consumer(kafkalab.client_config(
    group_id=kafkalab.group("payments"),
    client_id=f"payments-{pod}",
    group_instance_id=f"payments-{pod}",  # the same id on every start of this pod: a static member
    session_timeout_ms=30000,             # longer than a restart takes
    auto_offset_reset="earliest",
    enable_auto_commit=True,
))


def on_assign(c, partitions):
    print(f"payments-{pod} assigned {sorted(p.partition for p in partitions)}")


consumer.subscribe([kafkalab.topic("orders")], on_assign=on_assign)

started = time.time()
try:
    while time.time() - started < 25:
        msg = consumer.poll(0.5)
        if msg is None:
            continue
        if msg.error():
            raise KafkaException(msg.error())
        kafkalab.work(20)
        kafkalab.sink({"order_id": json.loads(msg.value())["order_id"], "pod": pod})
finally:
    consumer.close()
