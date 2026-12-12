import json

from confluent_kafka import Producer

import kafkalab

TOPIC = kafkalab.topic("order-events")

producer = Producer(kafkalab.client_config(enable_idempotence=True))
with open("events.jsonl") as f:
    events = [json.loads(line) for line in f if line.strip()]

for event in events:
    producer.produce(TOPIC, key=event["order_id"], value=json.dumps(event))
producer.flush(10)
print(f"wrote {len(events)} events for {len({e['order_id'] for e in events})} orders")
