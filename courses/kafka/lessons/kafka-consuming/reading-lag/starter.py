import json

from confluent_kafka import ConsumerGroupTopicPartitions, TopicPartition
from confluent_kafka.admin import AdminClient, OffsetSpec

import kafkalab

TOPIC = kafkalab.topic("orders")
GROUP = kafkalab.group("payments")

admin = AdminClient(kafkalab.client_config())

# 1. What the group has committed, per partition.
res = admin.list_consumer_group_offsets([ConsumerGroupTopicPartitions(GROUP)])[GROUP].result(15)
committed = {tp.partition: tp.offset for tp in res.topic_partitions if tp.topic == TOPIC}

# 2. TODO: the log end (high watermark) of every partition, with admin.list_offsets and OffsetSpec

# 3. TODO: lag per partition: how many records the group still has to read
lag = {p: 0 for p in sorted(committed)}
print(json.dumps({"lag": lag, "total": sum(lag.values())}))
