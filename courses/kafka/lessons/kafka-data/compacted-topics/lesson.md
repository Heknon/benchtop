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
  - Look for the topic configuration setting that chooses between deleting old segments by age and compacting them by key.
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

An order moves through five statuses (`created`, `paid`, `packed`, `shipped`,
`delivered`). A support dashboard wants to boot up, read `order-status` from
the beginning, and hold the current status of every order in memory. On a
normal topic with time-based retention (`cleanup.policy=delete`), two things go
wrong: the replay grows linearly with every historical update, and the moment
retention expires an old segment, any quiet order whose last update lived in
that segment vanishes from the dashboard entirely.

A **compacted topic** (`cleanup.policy=compact`) solves both problems. Instead
of deleting whole segments by age, the broker keeps at least the latest record
for every key indefinitely and discards older superseded values for that key.
The topic behaves like a replayable key-value table: the key is the primary
key, and the newest value for that key is the current row.

```text
  written:    o1:created  o2:created  o1:paid  o1:packed  o2:paid
  compacted:                                   o1:packed  o2:paid
```

`cleanup.policy` controls how the broker reclaims space: `delete` (the default)
drops old segments after `retention.ms`, `compact` deduplicates by key, and
`compact,delete` does both.

## How the log cleaner actually works

Compaction does not happen synchronously when a producer writes a record. Each
partition is split into sequential **segment files** on disk. The broker
appends new records to the newest file — the **active segment** — and only
closes (rolls) it when it reaches `segment.ms` (7 days by default) or
`segment.bytes` (1 GiB by default).

A background broker thread called the **log cleaner** scans only **closed**
segments, never the active segment. Even then, it skips a partition until the
**dirty ratio** (bytes written since the last clean divided by total log size)
exceeds `min.cleanable.dirty.ratio` (`0.5` by default):

```text
  [ seg 0 ][ seg 1 ][ seg 2 ][ seg 3 ][ active segment ]
  |<------- cleaner may compact ------>| never touched
```

Two practical consequences follow immediately:

1. With default settings, a freshly created compacted topic may not compact a
   single record for seven days, because all writes sit inside the active
   segment.
2. Even after compaction runs, the active segment still holds whatever was
   written most recently, including duplicate keys. Consumers must still
   overwrite their local map on each record; compaction bounds replay size
   rather than guaranteeing a single record per key.

## Configuring a compacted topic from code

You pass topic settings through `NewTopic(..., config={...})` when creating the
topic with `AdminClient`:

```python
from confluent_kafka.admin import AdminClient, NewTopic

topic = NewTopic(
    name,
    num_partitions=3,
    replication_factor=3,
    config={
        "cleanup.policy": "compact",
        "segment.ms": "1000",
    },
)
AdminClient(kafkalab.client_config()).create_topics([topic])[name].result(30)
```

> [!NOTE]
> Short `segment.ms` values (like `"1000"` ms) are useful in a lab so segments
> roll and the cleaner runs during a short test. In production, keep
> `segment.ms` in hours or days: every segment costs open file descriptors and
> memory-mapped index files on the broker.

## Common traps

- **Setting `cleanup.policy=compact` and expecting immediate shrinkage**: if
  `segment.ms` and `segment.bytes` stay at their defaults, every record sits in
  the active segment for up to a week and the cleaner cannot touch it.
- **Producing records with a `None` key**: Kafka rejects unkeyed records on a
  compacted topic with a broker error because there is no key to compact by.
- **Assuming a compacted topic contains at most one record per key**:
  compaction guarantees *at least* the latest value per key. Duplicates remain
  in the active segment and in uncleaned closed segments until the cleaner
  reaches them.

## Try it

The starter creates `order-status` with default topic settings and writes five
status transitions for each of 20 orders (100 records total), pausing 1.5
seconds between rounds. Update the topic configuration so `order-status` is
compacted and segments roll quickly enough for the log cleaner to compact the
closed segments within this run.

### What to look for

All 20 orders end on `delivered`, each order's `version` only moves forward,
and the topic holds far fewer than the 100 records written (around 40: one
compacted record per order in closed segments plus the final `delivered` record
in the active segment).
