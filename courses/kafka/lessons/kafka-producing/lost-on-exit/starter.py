"""Nightly job: publish yesterday's 1000 price changes, then exit."""
import json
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
# TODO: the job reports success, but the topic stays empty. Make sure the records
# have left before the process ends, and fail the job if some did not.
print("published 1000 price changes")
