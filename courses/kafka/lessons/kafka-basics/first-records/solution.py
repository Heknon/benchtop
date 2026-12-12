import time

from confluent_kafka import Consumer, Producer

import kafkalab

TOPIC = kafkalab.topic("greetings")

producer = Producer(kafkalab.client_config())
for i in range(20):
    producer.produce(TOPIC, key=str(i), value=f"greeting {i}")
producer.flush(10)

consumer = Consumer(kafkalab.client_config(group_id=kafkalab.group("reader"), auto_offset_reset="earliest"))
consumer.subscribe([TOPIC])
seen = 0
deadline = time.time() + 15
while seen < 20 and time.time() < deadline:
    msg = consumer.poll(1.0)
    if msg is None or msg.error():
        continue
    print(msg.value().decode())
    seen += 1
consumer.close()
