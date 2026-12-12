import json
import time

from confluent_kafka import Consumer

import kafkalab

TOPIC = kafkalab.topic("orders")

consumer = Consumer(kafkalab.client_config(group_id=kafkalab.group("billing"), auto_offset_reset="earliest"))
consumer.subscribe([TOPIC])

read, failed, idle_since = 0, 0, time.time()
while time.time() - idle_since < 5:
    msg = consumer.poll(1.0)
    if msg is None or msg.error():
        continue
    idle_since = time.time()
    try:
        # TODO: checkout writes these values through the schema registry, not as JSON.
        order = json.loads(msg.value())
    except ValueError as e:
        failed += 1
        print(f"cannot decode partition {msg.partition()} offset {msg.offset()}: {e}")
        continue
    kafkalab.sink(order)
    read += 1
consumer.close()
print(f"decoded {read} orders, {failed} failed")
