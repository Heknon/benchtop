import json
import time

from confluent_kafka import Producer
from confluent_kafka.admin import AdminClient, NewTopic

import kafkalab

TOPIC = kafkalab.topic("order-status")
STATUSES = ["created", "paid", "packed", "shipped", "delivered"]

admin = AdminClient(kafkalab.client_config())
# TODO: this topic keeps every status change for seven days and then drops them all.
# Make it keep the latest status of each order instead, and let the cleaner get to
# work within this run.
topic = NewTopic(TOPIC, num_partitions=3, replication_factor=3, config={})
admin.create_topics([topic])[TOPIC].result(30)

producer = Producer(kafkalab.client_config())
orders = [f"o-{5001 + i}" for i in range(20)]
for version, status in enumerate(STATUSES):
    for oid in orders:
        producer.produce(TOPIC, key=oid, value=json.dumps({"order_id": oid, "status": status, "version": version}))
    producer.flush(10)
    print(f"every order is now {status}")
    time.sleep(1.5)  # the lab's day: one status change per order per 1.5 s
