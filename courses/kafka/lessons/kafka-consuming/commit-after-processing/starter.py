import json
import time

from confluent_kafka import Consumer, KafkaException

import kafkalab

consumer = Consumer(kafkalab.client_config(
    group_id=kafkalab.group("payments"),
    auto_offset_reset="earliest",
    session_timeout_ms=6000,     # a killed member leaves the group after 6 s
    enable_auto_commit=True,     # TODO: when are these offsets committed, and for which records?
    auto_commit_interval_ms=1000,
))
consumer.subscribe([kafkalab.topic("orders")])

started, last = time.time(), None
try:
    while time.time() - (last or started) < (10 if last else 40):
        batch = consumer.consume(100, timeout=1.0)
        if not batch:
            continue
        last = time.time()
        for msg in batch:
            if msg.error():
                raise KafkaException(msg.error())
            order = json.loads(msg.value())
            kafkalab.work(60)  # charge the card
            kafkalab.sink({"order_id": order["order_id"]})
        # TODO: commit here, once the batch has been processed
finally:
    consumer.close()
