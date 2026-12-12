# create_topics without waiting on the future: the topic is not created and a second run is not handled
from confluent_kafka.admin import AdminClient, NewTopic

import kafkalab

TOPIC = kafkalab.topic("invoices")

admin = AdminClient(kafkalab.client_config())

# TODO: 6 partitions, replication factor 3, records kept for three days.
# TODO: wait for the result, and let a second run of this script succeed too.
admin.create_topics([NewTopic(TOPIC)])
print("asked for", TOPIC)
