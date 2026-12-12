import os
import time

from confluent_kafka import Consumer
from confluent_kafka.schema_registry import SchemaRegistryClient
from confluent_kafka.schema_registry.avro import AvroDeserializer
from confluent_kafka.serialization import MessageField, SerializationContext

import kafkalab

TOPIC = kafkalab.topic("orders")

registry = SchemaRegistryClient({"url": os.environ["SCHEMA_REGISTRY_URL"]})
avro = AvroDeserializer(registry)

consumer = Consumer(kafkalab.client_config(group_id=kafkalab.group("billing"), auto_offset_reset="earliest"))
consumer.subscribe([TOPIC])

read, idle_since = 0, time.time()
while time.time() - idle_since < 5:
    msg = consumer.poll(1.0)
    if msg is None or msg.error():
        continue
    idle_since = time.time()
    order = avro(msg.value(), SerializationContext(msg.topic(), MessageField.VALUE))
    kafkalab.sink(order)
    read += 1
consumer.close()
print(f"decoded {read} orders")
