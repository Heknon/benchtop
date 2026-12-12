# keys serialized as 4-byte integers instead of the order id string
import json

from confluent_kafka import SerializingProducer
from confluent_kafka.serialization import IntegerSerializer

import kafkalab

TOPIC = kafkalab.topic("orders")


def to_json(order, ctx):
    return json.dumps(order).encode("utf-8")


producer = SerializingProducer(kafkalab.client_config(
    key_serializer=IntegerSerializer(),
    value_serializer=to_json,
))

with open("orders.jsonl") as f:
    orders = [json.loads(line) for line in f if line.strip()]

for order in orders:
    producer.produce(TOPIC, key=int(order["order_id"][2:]), value=order)
producer.flush(10)
print(f"wrote {len(orders)} orders")
