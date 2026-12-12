"""The checkout service: publish an `order-placed` event for each incoming request."""

import json
import random
import uuid

import kafkalab
from confluent_kafka import Producer

TOPIC = kafkalab.topic("orders")


def incoming():
    """30 checkout requests. Each arrived with its own trace id (from the HTTP traceparent)."""
    rng = random.Random(7)
    for i in range(30):
        yield uuid.UUID(int=rng.getrandbits(128)).hex, {"order": f"o-{500 + i}", "total": rng.randint(5, 400)}


producer = Producer(kafkalab.client_config(acks="all"))

for trace_id, order in incoming():
    # TODO: downstream services need the trace id, which service wrote the event, and how
    # the value is encoded, without parsing the value. Send them with the record.
    producer.produce(TOPIC, key=order["order"], value=json.dumps(order))
    producer.poll(0)

producer.flush(30)
print("published 30 orders")
