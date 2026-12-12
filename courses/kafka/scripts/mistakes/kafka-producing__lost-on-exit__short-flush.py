# flush(0.05) before exit: the queue is not drained and most records are lost
"""Nightly job: publish yesterday's 1000 price changes, then exit."""
import json
import sys

from confluent_kafka import Producer

import kafkalab

TOPIC = kafkalab.topic("price-changes")


def publish(producer: Producer) -> None:
    for seq in range(1000):
        change = {"seq": seq, "sku": f"sku-{seq % 97}", "price_cents": 1000 + seq}
        producer.produce(TOPIC, key=change["sku"], value=json.dumps(change))
        producer.poll(0)


producer = Producer(kafkalab.client_config())
publish(producer)
remaining = producer.flush(0.05)  # wait for every queued record to be delivered or fail
if remaining:
    sys.exit(f"{remaining} records were still queued after 30 s")
print("published 1000 price changes")
