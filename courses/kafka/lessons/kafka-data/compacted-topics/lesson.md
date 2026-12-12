---
title: Compacted topics as tables
summary: Create a topic that keeps the latest status of every order, and watch the cleaner shrink it.
kind: code
stage: happy
minutes: 9
concepts: [compaction]
assumes: [Creating topics from code]
sources:
  - target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/common/config/TopicConfig.java#CLEANUP_POLICY_CONFIG
  - target/kafka-4.3.2-src/storage/src/main/java/org/apache/kafka/storage/internals/log/LogCleaner.java
kafka:
  topics:
    - {name: order-status, create: false}
  check_wait_s: 40
runtime:
  timeout: 40
hints:
  - "`TopicConfig.java` lists every topic setting with its documentation. Look for the one that chooses between deleting old segments and compacting them."
  - The cleaner never touches the segment the broker is still writing to. How long does a segment stay open by default?
  - The cleaner also waits until enough of a log is dirty. Which setting says how much is enough?
checks:
  - id: policy
    type: topic
    title: "`order-status` is a compacted topic"
    topic: order-status
    config: {cleanup.policy: compact}
    pass: "`order-status` has `cleanup.policy=compact`."
  - id: latest
    type: records
    title: Every order's latest status is on the topic
    topic: order-status
    where: {status: delivered}
    keys: 20
    count: 20
    pass: All 20 orders have their `delivered` record.
  - id: order
    type: records
    title: For each order, statuses only move forward in the log
    topic: order-status
    keys: 20
    ordered_by: version
    pass: For each of the 20 orders, `version` only goes up in the log.
  - id: compacted
    type: records
    title: The cleaner removed superseded statuses
    topic: order-status
    count: {max: 50}
    hint: Of the 100 status changes written, the cleaner should leave about 40.
    pass: The cleaner left 40 of the 100 records written.
  - id: clean
    type: exit
    title: The program exits cleanly
---

An order's status changes five times on its way to the customer. A service that
needs "the current status of every order" can read every change from the beginning
and keep the last one per order, but on a topic that keeps everything for a week the
replay grows with traffic, and once retention deletes a segment, the orders whose
only record was in it are gone from the table.

A **compacted topic** keeps, for each key, at least the latest record, and over time
drops the older ones. It behaves like a table you can replay: the key is the primary
key and the newest value is the row.

```text
 written:    o1:created o2:created o1:paid o1:packed o2:paid
 compacted:                                o1:packed o2:paid
```

`cleanup.policy` chooses what the broker does with old data: `delete` (the default)
drops whole segments after `retention.ms`, `compact` keeps the latest value per key,
and `compact,delete` does both.

Compaction is lazy, and it works on segments. A partition's log is a series of
segment files; the broker appends to the newest, the **active segment**, and starts a
new one after `segment.ms` (7 days by default) or `segment.bytes`. The log cleaner, a
background thread on each broker, only compacts closed segments, and only when the
dirty share of the log (written since the last clean) exceeds
`min.cleanable.dirty.ratio` (0.5 by default):

```text
 [ seg 0 ][ seg 1 ][ seg 2 ][ seg 3 ][ active ]
 |<------ cleaner may compact ----->| never touched
```

So a compacted topic with the defaults may not compact anything for a week, and the
active segment always holds whatever was written last, duplicates included. A reader
still has to keep the last value per key; compaction bounds how much it reads.

Topics are created with their configuration from code:

```python
from confluent_kafka.admin import AdminClient, NewTopic

topic = NewTopic(name, num_partitions=3, replication_factor=3,
                 config={"cleanup.policy": "compact", "segment.ms": "1000"})
AdminClient(kafkalab.client_config()).create_topics([topic])[name].result(30)
```

The values here are lab-sized so the cleaner works within one run. In production
`segment.ms` stays in hours or days: every segment is open files on the broker.

## Common traps

- `cleanup.policy=compact` alone, and nothing shrinks: the records are all still in
  the active segment, waiting for a roll that is a week away.
- Records without a key. The broker refuses them on a compacted topic, since there
  is nothing to compact by.
- Expecting exactly one record per key. Compaction guarantees at least the latest;
  until the cleaner runs, and always in the active segment, you see more.

## Try it

The starter creates `order-status` with the default configuration and writes five
statuses for each of twenty orders, one round every 1.5 seconds. Configure the topic
so it is compacted, and so the cleaner can get to the closed segments during the run.

### What to look for

All twenty orders end on `delivered`, and the topic holds far fewer than the hundred
records written. Expect each order to keep two records: the last status in a cleaned
segment and the final one in the active segment.
