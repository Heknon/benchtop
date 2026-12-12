import json

from confluent_kafka import SerializingProducer

import kafkalab

TOPIC = kafkalab.topic("orders")


def to_bytes(obj, ctx):
    # TODO: this turns any object into bytes, but repr() is Python's own notation.
    # Use a serializer for the key and another for the value that a consumer in
    # any language can decode.
    return repr(obj).encode("utf-8")


producer = SerializingProducer(kafkalab.client_config(
    key_serializer=to_bytes,
    value_serializer=to_bytes,
))

with open("orders.jsonl") as f:
    orders = [json.loads(line) for line in f if line.strip()]

for order in orders:
    producer.produce(TOPIC, key=order["order_id"], value=order)
producer.flush(10)
print(f"wrote {len(orders)} orders")
