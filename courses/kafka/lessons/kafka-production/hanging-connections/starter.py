import os
import sys

from confluent_kafka import KafkaException, Producer

import kafkalab

TOPIC = kafkalab.topic("audit-events")

# TODO: this client waits and never delivers anything. Read what librdkafka logs, and
# fix the connection settings.
conf = {
    "bootstrap.servers": os.environ["KAFKA_SSL_BOOTSTRAP"],
    "security.protocol": "SASL_PLAINTEXT",
    "sasl.mechanism": "SCRAM-SHA-512",
    "sasl.username": os.environ["KAFKA_USERNAME"],
    "sasl.password": os.environ["KAFKA_PASSWORD"],
    # Give up on a record after 15 s instead of the default 300 s, so a broken
    # connection shows up as failed deliveries rather than a silent wait.
    "delivery.timeout.ms": 15000,
}

failed = []
producer = Producer(conf)
try:
    md = producer.list_topics(timeout=10)
    print("connected to", ", ".join(f"{b.host}:{b.port}" for b in md.brokers.values()))
except KafkaException as e:
    print("no metadata after 10 s:", e)
for i in range(5):
    producer.produce(TOPIC, key=f"user-{i}", value=f'{{"event_id": "e-{i}", "action": "logout"}}',
                     on_delivery=lambda err, msg: err and failed.append(err))
left = producer.flush(20)
print(f"delivered {5 - left - len(failed)} of 5")
if left or failed:
    print("delivery failed:", failed[:1] or f"{left} still queued")
    sys.exit(1)
