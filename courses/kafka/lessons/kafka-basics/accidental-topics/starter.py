import os
import sys
import time

from confluent_kafka import Consumer
from confluent_kafka.admin import AdminClient

import kafkalab

# The deployment says which topic to read. Your program cannot know whether it is right.
TOPIC = kafkalab.topic(os.environ["NOTIFY_TOPIC"])

# Fail fast: refuse to start when the topic is missing.
# TODO: this check has a side effect. Find a way to ask that has none.
admin = AdminClient(kafkalab.client_config())
md = admin.list_topics(TOPIC, timeout=10)
if md.topics[TOPIC].error is not None:
    sys.exit(f"cannot start: {md.topics[TOPIC].error}")

consumer = Consumer(kafkalab.client_config(group_id=kafkalab.group("notifier"), auto_offset_reset="earliest"))
consumer.subscribe([TOPIC])
sent = 0
deadline = time.time() + 8
while time.time() < deadline:
    msg = consumer.poll(0.5)
    if msg is None or msg.error():
        continue
    print("email for", msg.value().decode())
    sent += 1
consumer.close()
print(f"sent {sent} emails")
