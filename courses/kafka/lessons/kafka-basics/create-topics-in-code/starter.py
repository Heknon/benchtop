from confluent_kafka.admin import AdminClient, NewTopic

import kafkalab

TOPIC = kafkalab.topic("invoices")

admin = AdminClient(kafkalab.client_config())

# TODO: 6 partitions, replication factor 3, records kept for three days.
spec = NewTopic(TOPIC)

# TODO: this script runs on every deploy. Let a second run succeed too.
admin.create_topics([spec])[TOPIC].result(30)
print("created", TOPIC)
