# no producer.flush() before exit and the consumer starts at latest: records are lost or never read
import time
from confluent_kafka import Consumer, Producer
import kafkalab
TOPIC = kafkalab.topic("greetings")
producer = Producer(kafkalab.client_config())
for i in range(20):
    producer.produce(TOPIC, key=str(i), value=f"greeting {i}")
consumer = Consumer(kafkalab.client_config(group_id=kafkalab.group("reader"), auto_offset_reset="latest"))
consumer.subscribe([TOPIC])
deadline = time.time() + 8
while time.time() < deadline:
    msg = consumer.poll(1.0)
    if msg is None or msg.error():
        continue
    print(msg.value().decode())
consumer.close()
