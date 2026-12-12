# no fail-fast check: the consumer polls a missing topic, ignores the errors and exits 0
import os, time
from confluent_kafka import Consumer
import kafkalab
TOPIC = kafkalab.topic(os.environ["NOTIFY_TOPIC"])
consumer = Consumer(kafkalab.client_config(group_id=kafkalab.group("notifier"), auto_offset_reset="earliest"))
consumer.subscribe([TOPIC])
deadline = time.time() + 20
while time.time() < deadline:
    msg = consumer.poll(0.5)
    if msg is None or msg.error():
        continue
consumer.close()
