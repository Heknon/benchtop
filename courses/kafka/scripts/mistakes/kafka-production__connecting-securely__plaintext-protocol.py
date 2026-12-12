# SASL_PLAINTEXT against the TLS listener: no encryption, the connection does not work
import os
import time

from confluent_kafka import Consumer, Producer

import kafkalab

TOPIC = kafkalab.topic("audit-events")

# The secured listener: TLS for encryption and the broker's identity, SCRAM for ours.
secure = {
    "bootstrap.servers": os.environ["KAFKA_SSL_BOOTSTRAP"],
    "security.protocol": "SASL_PLAINTEXT",
    "ssl.ca.location": "ca.pem",
    "sasl.mechanism": "SCRAM-SHA-512",
    "sasl.username": os.environ["KAFKA_USERNAME"],
    "sasl.password": os.environ["KAFKA_PASSWORD"],
}

producer = Producer(secure | {"socket.timeout.ms": 10000})
md = producer.list_topics(timeout=10)
print("connected to", ", ".join(f"{b.host}:{b.port}" for b in md.brokers.values()))
for i in range(10):
    producer.produce(TOPIC, key=f"user-{i % 3}", value=f'{{"event_id": "e-{i}", "action": "login"}}')
left = producer.flush(15)
print("delivered", 10 - left, "of 10")

consumer = Consumer(secure | {"group.id": kafkalab.group("auditor"), "auto.offset.reset": "earliest"})
consumer.subscribe([TOPIC])
seen = 0
deadline = time.time() + 20
while seen < 10 and time.time() < deadline:
    msg = consumer.poll(1.0)
    if msg is None or msg.error():
        continue
    print("read", msg.value().decode())
    seen += 1
consumer.close()
print("read", seen, "of 10")
