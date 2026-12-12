# acks=0: the producer never waits for the broker, so delivery reports carry offset -1 and prove nothing
import json

from confluent_kafka import Producer
from confluent_kafka.admin import AdminClient, NewTopic

import kafkalab

TOPIC = kafkalab.topic("payments")

admin = AdminClient(kafkalab.client_config())
spec = NewTopic(TOPIC, num_partitions=3, replication_factor=3,
                config={"min.insync.replicas": "2"})
admin.create_topics([spec])[TOPIC].result(30)

producer = Producer(kafkalab.client_config(acks=0, delivery_timeout_ms=15000))
counts = {"delivered": 0, "failed": 0}


def report(err, msg):
    if err is not None:
        counts["failed"] += 1
        print(f"failed seq={json.loads(msg.value())['seq']}: {err.name()}")
    else:
        counts["delivered"] += 1
        print(f"delivered seq={json.loads(msg.value())['seq']} offset={msg.offset()}")


for seq in range(50):
    producer.produce(TOPIC, key=f"pay-{seq}", value=json.dumps({"seq": seq}), on_delivery=report)
    producer.poll(0)
producer.flush(30)
print(json.dumps(counts))
