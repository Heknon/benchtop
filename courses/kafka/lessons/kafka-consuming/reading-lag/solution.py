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

# 2. The log end (high watermark) of every partition of the topic.
partitions = admin.list_topics(TOPIC, timeout=10).topics[TOPIC].partitions
ends = admin.list_offsets({TopicPartition(TOPIC, p): OffsetSpec.latest() for p in partitions}, request_timeout=15)
end = {tp.partition: f.result(15).offset for tp, f in ends.items()}

# 3. Lag: records the group still has to read. No commit yet (offset < 0) means all of them.
lag = {p: end[p] - (committed[p] if committed.get(p, -1) >= 0 else 0) for p in sorted(end)}
for p in sorted(end):
    print(f"partition {p}: end {end[p]}, committed {committed.get(p)}, lag {lag[p]}")
print(json.dumps({"lag": lag, "total": sum(lag.values())}))
