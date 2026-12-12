import os
from confluent_kafka import Consumer
from confluent_kafka.schema_registry import SchemaRegistryClient
from confluent_kafka.schema_registry.avro import AvroDeserializer
from confluent_kafka.serialization import SerializationContext, MessageField
from kafkalab import client_config
c = Consumer(client_config({"group.id": os.environ["KAFKA_PREFIX"] + "g", "auto.offset.reset": "earliest"}))
c.subscribe([os.environ["TOPIC"]])
des = AvroDeserializer(SchemaRegistryClient({"url": os.environ["SCHEMA_REGISTRY_URL"]}))
n = 0
while n < 5:
    m = c.poll(5)
    if m is None or m.error():
        continue
    v = des(m.value(), SerializationContext(m.topic(), MessageField.VALUE))
    print(v); n += 1
print("decoded", n)
c.close()
