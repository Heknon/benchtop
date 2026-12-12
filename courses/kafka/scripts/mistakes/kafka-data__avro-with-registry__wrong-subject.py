# serializes under the subject `<topic>-avro`: the schema is registered under a subject consumers do not look up
import json
import os

from confluent_kafka import Producer
from confluent_kafka.schema_registry import SchemaRegistryClient
from confluent_kafka.schema_registry.avro import AvroSerializer
from confluent_kafka.serialization import MessageField, SerializationContext, StringSerializer

import kafkalab

TOPIC = kafkalab.topic("orders")

registry = SchemaRegistryClient({"url": os.environ["SCHEMA_REGISTRY_URL"]})
with open("order.avsc") as f:
    avro = AvroSerializer(registry, f.read())
keys = StringSerializer("utf_8")

producer = Producer(kafkalab.client_config())
with open("orders.jsonl") as f:
    orders = [json.loads(line) for line in f if line.strip()]

for order in orders:
    value = avro(order, SerializationContext(TOPIC + "-avro", MessageField.VALUE))
    producer.produce(TOPIC, key=keys(order["order_id"]), value=value)
producer.flush(10)
print(f"wrote {len(orders)} Avro orders")
