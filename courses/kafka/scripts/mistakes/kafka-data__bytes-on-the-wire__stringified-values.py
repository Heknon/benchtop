# every value field turned into a string: amounts are no longer numbers on the wire
import json

from confluent_kafka import SerializingProducer
from confluent_kafka.serialization import StringSerializer

import kafkalab

TOPIC = kafkalab.topic("orders")


def to_json(order, ctx):
    return json.dumps(order).encode("utf-8")


producer = SerializingProducer(kafkalab.client_config(
    key_serializer=StringSerializer("utf_8"),
    value_serializer=to_json,
))

with open("orders.jsonl") as f:
    orders = [json.loads(line) for line in f if line.strip()]

for order in orders:
    producer.produce(TOPIC, key=order["order_id"], value={k: str(v) for k, v in order.items()})
producer.flush(10)
print(f"wrote {len(orders)} orders")
