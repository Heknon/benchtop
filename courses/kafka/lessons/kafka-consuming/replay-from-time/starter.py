import json
import os
import time
from datetime import datetime

from confluent_kafka import Consumer, KafkaException

import kafkalab

# The incident started at 00:02:30 UTC; reprocess everything from then on.
REPLAY_FROM = datetime.fromisoformat(os.environ["REPLAY_FROM"])
replay_ms = int(REPLAY_FROM.timestamp() * 1000)


def on_assign(c, partitions):
    # TODO: start each partition at the first record written at or after REPLAY_FROM
    for p in partitions:
        p.offset = 0
    c.assign(partitions)


consumer = Consumer(kafkalab.client_config(group_id=kafkalab.group("replay"), enable_auto_commit=False))
consumer.subscribe([kafkalab.topic("orders")], on_assign=on_assign)

started, last = time.time(), None
try:
    while time.time() - (last or started) < (5 if last else 20):
        msg = consumer.poll(0.5)
        if msg is None:
            continue
        if msg.error():
            raise KafkaException(msg.error())
        last = time.time()
        order = json.loads(msg.value())
        kafkalab.sink({"order_id": order["order_id"], "ts": msg.timestamp()[1]})
finally:
    consumer.close()
