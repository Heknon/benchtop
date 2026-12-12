import time

from confluent_kafka import Consumer, Producer

import kafkalab

TOPIC = kafkalab.topic("greetings")

producer = Producer(kafkalab.client_config())
# TODO: produce twenty records, "greeting 0" to "greeting 19", and make sure they are sent.

consumer = Consumer(kafkalab.client_config(group_id=kafkalab.group("reader"), auto_offset_reset="earliest"))
consumer.subscribe([TOPIC])
seen = 0
deadline = time.time() + 8
while seen < 20 and time.time() < deadline:
    msg = consumer.poll(1.0)
    if msg is None or msg.error():
        continue
    print(msg.value().decode())
    seen += 1
consumer.close()
