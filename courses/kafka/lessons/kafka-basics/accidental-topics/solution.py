import os
import sys
import time

from confluent_kafka import Consumer, KafkaException, TopicCollection
from confluent_kafka.admin import AdminClient

import kafkalab

# The deployment says which topic to read. Your program cannot know whether it is right.
TOPIC = kafkalab.topic(os.environ["NOTIFY_TOPIC"])

# Fail fast: refuse to start when the topic is missing. DescribeTopics only reads
# metadata; a metadata request that names the topic may create it.
admin = AdminClient(kafkalab.client_config())
try:
    admin.describe_topics(TopicCollection([TOPIC]))[TOPIC].result(10)
except KafkaException as e:
    sys.exit(f"cannot start: {e.args[0]}")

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
