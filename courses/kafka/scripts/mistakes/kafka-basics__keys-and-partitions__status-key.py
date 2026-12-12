# keyed by status instead of order id: one order's events spread over partitions and statuses pile onto few partitions
import json
import random
import time

from confluent_kafka import Producer

import kafkalab

TOPIC = kafkalab.topic("order-events")
rng = random.Random(7)

# 20 orders, each goes through created -> paid -> shipped. The events of different
# orders interleave, as they would in a real shop.
steps = ["created", "paid", "shipped"]
pending = {f"order-{i}": 0 for i in range(20)}
events = []
while pending:
    order = rng.choice(sorted(pending))
    events.append({"order_id": order, "seq": pending[order], "status": steps[pending[order]]})
    pending[order] += 1
    if pending[order] == len(steps):
        del pending[order]

producer = Producer(kafkalab.client_config())
for e in events:
    producer.produce(TOPIC, key=e["status"], value=json.dumps(e))
    producer.poll(0)
    time.sleep(0.05)  # events arrive over a few seconds
producer.flush(10)
print(f"produced {len(events)} events for 20 orders")
