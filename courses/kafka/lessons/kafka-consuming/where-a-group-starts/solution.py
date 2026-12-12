import json
import time

from confluent_kafka import Consumer, KafkaException

import kafkalab

consumer = Consumer(kafkalab.client_config(
    group_id=kafkalab.group("emails"),
    auto_offset_reset="earliest",  # a group with no committed offset starts at the log start
    enable_auto_commit=False,
))
consumer.subscribe([kafkalab.topic("orders")])

started, last = time.time(), None
try:
    while time.time() - (last or started) < (10 if last else 30):
        msg = consumer.poll(1.0)
        if msg is None:
            continue
        if msg.error():
            raise KafkaException(msg.error())
        last = time.time()
        order = json.loads(msg.value())
        kafkalab.sink({"order_id": order["order_id"], "email": f"confirmation for {order['order_id']}"})
        consumer.commit(msg, asynchronous=False)
finally:
    consumer.close()
