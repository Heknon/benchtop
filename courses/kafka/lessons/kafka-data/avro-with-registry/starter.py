import json
import os

from confluent_kafka import Producer
from confluent_kafka.schema_registry import SchemaRegistryClient
from confluent_kafka.schema_registry.avro import AvroSerializer
from confluent_kafka.serialization import MessageField, SerializationContext, StringSerializer

import kafkalab

TOPIC = kafkalab.topic("orders")

registry = SchemaRegistryClient({"url": os.environ["SCHEMA_REGISTRY_URL"]})
keys = StringSerializer("utf_8")
# TODO: build an AvroSerializer from the schema in order.avsc.

producer = Producer(kafkalab.client_config())
with open("orders.jsonl") as f:
    orders = [json.loads(line) for line in f if line.strip()]

for order in orders:
    # TODO: serialize the value with the Avro serializer instead of JSON.
    value = json.dumps(order).encode()
    producer.produce(TOPIC, key=keys(order["order_id"]), value=value)
producer.flush(10)
print(f"wrote {len(orders)} orders")
