# murmur2 partitioner but JSON-encoded keys: the key bytes differ from the Java service's, so placement differs
"""The payments service: publish a `paid` event for each of 40 orders to `order-events`.

The order service, written in Java, publishes the `created` events to the same topic,
keyed by order id. The fulfilment consumer relies on every event of an order being on
one partition, in order.
"""

import json

import kafkalab
from confluent_kafka import Producer

TOPIC = kafkalab.topic("order-events")

producer = Producer(kafkalab.client_config(acks="all", partitioner="murmur2_random"))

placed = {}
for i in range(40):
    order = f"order-{1000 + i}"
    event = {"type": "paid", "order": order, "amount": (i * 37) % 500 + 10}
    producer.produce(TOPIC, key=json.dumps(order), value=json.dumps(event),
                     on_delivery=lambda err, msg: placed.__setitem__(msg.key().decode(), msg.partition()))
    producer.poll(0)

producer.flush(30)
print(json.dumps({"paid": len(placed), "partitions_used": len(set(placed.values()))}))
