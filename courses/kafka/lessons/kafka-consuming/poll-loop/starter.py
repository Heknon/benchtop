import json
import time

from confluent_kafka import Consumer

import kafkalab

consumer = Consumer(kafkalab.client_config(
    group_id=kafkalab.group("payments"),
    auto_offset_reset="earliest",
))
consumer.subscribe([kafkalab.topic("orders")])

processed = 0
deadline = time.time() + 15
while time.time() < deadline:
    msg = consumer.poll(1.0)
    if msg is None:
        # TODO: no record yet is normal (the group may still be joining); keep polling
        break
    # TODO: a message can carry an error instead of a record; check msg.error()
    order = json.loads(msg.value())
    kafkalab.sink({"order_id": order["order_id"], "partition": msg.partition(), "offset": msg.offset()})
    processed += 1
# TODO: close the consumer so it commits its final offsets and leaves the group
print(f"processed {processed} orders")
