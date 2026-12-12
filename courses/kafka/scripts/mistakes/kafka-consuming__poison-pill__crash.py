# no handling of the unreadable record: the consumer crashes on it and restarts into the same record
import json
import time

from confluent_kafka import DeserializingConsumer, Producer

import kafkalab


def order_from_json(value, ctx):
    return json.loads(value)


consumer = DeserializingConsumer(kafkalab.client_config(
    group_id=kafkalab.group("payments"),
    auto_offset_reset="earliest",
    enable_auto_commit=False,
    value_deserializer=order_from_json,
))
dlt = Producer(kafkalab.client_config(acks="all"))
consumer.subscribe([kafkalab.topic("orders")])

started, last = time.time(), None
try:
    while time.time() - (last or started) < (4 if last else 20):
        # TODO: poll() raises when a value is not valid JSON. Then what?
        msg = consumer.poll(0.5)
        if msg is None:
            continue
        last = time.time()
        order = msg.value()
        kafkalab.sink({"order_id": order["order_id"], "amount": order["amount"]})
        consumer.commit(message=msg, asynchronous=False)
finally:
    consumer.close()
