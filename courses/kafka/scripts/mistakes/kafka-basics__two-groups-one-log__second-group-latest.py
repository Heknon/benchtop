# the second group starts at latest, so it misses everything written before it joined
import time

from confluent_kafka import Consumer

import kafkalab

TOPIC = kafkalab.topic("orders")


def read_all(service: str, group: str) -> None:
    """Read `orders` as consumer group `group`, print each record under the service's name, commit."""
    consumer = Consumer(kafkalab.client_config(
        group_id=kafkalab.group(group),
        auto_offset_reset="earliest" if group == "billing" else "latest",
        enable_auto_commit=False,
    ))
    consumer.subscribe([TOPIC])
    seen, last = 0, time.time() + 6  # allow a few seconds to join the group
    while time.time() - last < 3:
        msg = consumer.poll(0.5)
        if msg is None or msg.error():
            continue
        print(f"{service} {msg.value().decode()}")
        seen += 1
        last = time.time()
    if seen:
        consumer.commit(asynchronous=False)
    consumer.close()
    print(f"{service}: read {seen} records")


read_all("billing", group="billing")
read_all("shipping", group="shipping")
