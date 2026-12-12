# offsets_for_times given seconds instead of milliseconds: the lookup lands at the start of the log
import json
import os

from confluent_kafka import TopicPartition
from confluent_kafka.admin import AdminClient, OffsetSpec

import kafkalab

TOPIC = kafkalab.topic("payments")
LOOKUP_MS = int(os.environ["LOOKUP_MS"])  # 2026-01-01T00:30:00Z

admin = AdminClient(kafkalab.client_config())
partitions = admin.list_topics(TOPIC, timeout=10).topics[TOPIC].partitions


def offsets(spec: OffsetSpec) -> dict[int, int]:
    futures = admin.list_offsets({TopicPartition(TOPIC, p): spec for p in partitions})
    return {tp.partition: f.result().offset for tp, f in futures.items()}


report = {
    "earliest": offsets(OffsetSpec.earliest()),
    "latest": offsets(OffsetSpec.latest()),
    "for_time": offsets(OffsetSpec.for_timestamp(LOOKUP_MS // 1000)),
}
print(json.dumps(report, sort_keys=True))
