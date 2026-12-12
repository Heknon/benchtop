"""Backfill yesterday's meter readings into `readings`, then find where 00:30 starts.

Each reading has `ts`, the time the meter took it (ms since the epoch, UTC). The readings
are one a minute from 2026-01-01T00:00:00Z. Analysts look up "from 00:30" by time.
"""

import json
import os

import kafkalab
from confluent_kafka import Consumer, Producer, TopicPartition

TOPIC = kafkalab.topic("readings")
START_MS = 1767225600000  # 2026-01-01T00:00:00Z
LOOKUP_MS = int(os.environ["LOOKUP_MS"])  # 2026-01-01T00:30:00Z


def readings():
    for i in range(60):
        yield {"meter": "m-17", "ts": START_MS + i * 60_000, "kwh": round(0.2 + (i % 7) * 0.05, 2)}


producer = Producer(kafkalab.client_config(acks="all"))
for r in readings():
    # TODO: the record's timestamp is what time lookups and time-based retention use.
    # Without one, it is the time of produce(), not the time of the reading.
    producer.produce(TOPIC, key=r["meter"], value=json.dumps(r))
    producer.poll(0)
producer.flush(30)

# Where do the readings from 00:30 on start?
consumer = Consumer(kafkalab.client_config(group_id=kafkalab.group("lookup")))
found = consumer.offsets_for_times([TopicPartition(TOPIC, 0, LOOKUP_MS)], timeout=15)
consumer.close()
print(json.dumps({"for_time": {str(tp.partition): tp.offset for tp in found}}))
