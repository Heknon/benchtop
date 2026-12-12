import json
import time

from confluent_kafka import Consumer, KafkaException

import kafkalab

consumer = Consumer(kafkalab.client_config(
    group_id=kafkalab.group("payments"),
    auto_offset_reset="earliest",
))
consumer.subscribe([kafkalab.topic("orders")])

processed = 0
idle_since = time.time()
try:
    # Run until no record has arrived for 5 seconds.
    while time.time() - idle_since < 5:
        msg = consumer.poll(1.0)
        if msg is None:
            continue
        if msg.error():
            raise KafkaException(msg.error())
        idle_since = time.time()
        order = json.loads(msg.value())
        kafkalab.sink({"order_id": order["order_id"], "partition": msg.partition(), "offset": msg.offset()})
        processed += 1
finally:
    consumer.close()  # commits the final offsets and leaves the group now
print(f"processed {processed} orders")
