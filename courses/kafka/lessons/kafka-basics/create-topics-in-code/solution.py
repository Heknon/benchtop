from confluent_kafka import KafkaError, KafkaException
from confluent_kafka.admin import AdminClient, NewTopic

import kafkalab

TOPIC = kafkalab.topic("invoices")
THREE_DAYS_MS = 3 * 24 * 60 * 60 * 1000

admin = AdminClient(kafkalab.client_config())
spec = NewTopic(TOPIC, num_partitions=6, replication_factor=3,
                config={"retention.ms": str(THREE_DAYS_MS)})

for name, future in admin.create_topics([spec]).items():
    try:
        future.result(30)  # wait: the request is only sent, not done, when create_topics returns
        print(f"created {name}")
    except KafkaException as e:
        if e.args[0].code() != KafkaError.TOPIC_ALREADY_EXISTS:
            raise
        print(f"{name} already exists")
