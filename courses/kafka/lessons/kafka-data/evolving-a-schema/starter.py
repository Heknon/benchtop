import json
import os
import time

from confluent_kafka import Consumer, Producer
from confluent_kafka.schema_registry import SchemaRegistryClient
from confluent_kafka.schema_registry.avro import AvroDeserializer, AvroSerializer
from confluent_kafka.serialization import MessageField, SerializationContext

import kafkalab

TOPIC = kafkalab.topic("orders")
registry = SchemaRegistryClient({"url": os.environ["SCHEMA_REGISTRY_URL"]})

# Version 2 of the order: checkout now records the currency.
# TODO: checkout cannot write with this schema. Change the schema (not the registry's
# settings) so that version 2 is accepted and billing keeps reading every order.
ORDER_V2 = json.dumps({"type": "record", "name": "Order", "namespace": "shop", "fields": [
    {"name": "order_id", "type": "string"},
    {"name": "tenant", "type": "string"},
    {"name": "amount_cents", "type": "int"},
    {"name": "placed_at", "type": "long"},
    {"name": "currency", "type": "string"},
]})

# ---- the new checkout: ten orders with version 2 -------------------------------
producer = Producer(kafkalab.client_config())
avro = AvroSerializer(registry, ORDER_V2)
try:
    for i in range(10):
        order = {"order_id": f"o-{4001 + i}", "tenant": "globex", "amount_cents": 1000 + i,
                 "placed_at": int(time.time() * 1000), "currency": "USD"}
        producer.produce(TOPIC, key=order["order_id"], value=avro(order, SerializationContext(TOPIC, MessageField.VALUE)))
    producer.flush(10)
    print("checkout wrote 10 orders with the new schema")
except Exception as e:
    print(f"checkout could not write with the new schema: {e}")

# ---- billing, not yet upgraded: still reads with version 1 (do not change) ------
with open("order_v1.avsc") as f:
    old = AvroDeserializer(registry, f.read())
consumer = Consumer(kafkalab.client_config(group_id=kafkalab.group("billing"), auto_offset_reset="earliest"))
consumer.subscribe([TOPIC])
read, failed, idle_since = 0, 0, time.time()
while time.time() - idle_since < 5:
    msg = consumer.poll(1.0)
    if msg is None or msg.error():
        continue
    idle_since = time.time()
    try:
        order = old(msg.value(), SerializationContext(TOPIC, MessageField.VALUE))
    except Exception as e:
        failed += 1
        print(f"billing cannot read offset {msg.offset()} on partition {msg.partition()}: {e}")
        continue
    kafkalab.sink(order)
    read += 1
consumer.close()
print(f"billing read {read} orders, {failed} failed")
