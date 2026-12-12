import json
import os

from confluent_kafka import Consumer, TopicPartition

import kafkalab

TOPIC = kafkalab.topic("payments")
LOOKUP_MS = int(os.environ["LOOKUP_MS"])  # 2026-01-01T00:30:00Z

consumer = Consumer(kafkalab.client_config(group_id=kafkalab.group("inspector")))
partitions = consumer.list_topics(TOPIC, timeout=10).topics[TOPIC].partitions

earliest, latest = {}, {}
for p in partitions:
    low, high = consumer.get_watermark_offsets(TopicPartition(TOPIC, p), timeout=10)
    # TODO: these assume every partition starts at 0 and that "latest" is the last
    # record's offset. Report the log start and the log end the broker reports.
    earliest[p] = 0
    latest[p] = high - 1

# TODO: the first offset per partition whose record timestamp is at or after LOOKUP_MS.
for_time = {p: 0 for p in partitions}

print(json.dumps({"earliest": earliest, "latest": latest, "for_time": for_time}, sort_keys=True))
consumer.close()
