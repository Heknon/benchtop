---
title: Replaying from a point in time
summary: Reprocess every order written since an incident began, and nothing before it, by turning a timestamp into offsets.
kind: code
stage: options
minutes: 8
concepts: [seek-replay]
assumes: [Offsets, log start and log end]
sources:
  - target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/clients/admin/OffsetSpec.java
  - target/confluent_kafka-2.16.2/src/confluent_kafka/cimpl.pyi
kafka:
  topics:
    - name: orders
      partitions: 3
      config: {retention.ms: "-1"}
      seed: {count: 300, key: "o-{i}", value: '{{"order_id": "o-{i}"}}', timestamp: "{1767225600000 + i * 1000}"}
  groups: [replay]
  env: {REPLAY_FROM: "2026-01-01T00:02:30+00:00"}
runtime:
  timeout: 40
hints:
  - Offsets and times are different axes. Which consumer method takes a timestamp and gives back an offset per partition?
  - "That method reads the time from each `TopicPartition`'s `offset` field, and returns the offsets in the same field."
checks:
  - id: nothing-before
    type: sink
    title: No order written before 00:02:30 was reprocessed
    where: {ts: {lt: 1767225750000}}
    count: 0
    fail: "Orders written before 00:02:30 were reprocessed."
    pass: Nothing written before 00:02:30 reached the sink.
  - id: everything-after
    type: compare
    title: Every order written at or after 00:02:30 was reprocessed once
    topic: orders
    where: {timestamp: {gte: 1767225750000}}
    field: order_id
    sink: true
    pass: All 150 orders from 00:02:30 on were reprocessed, once each, and none before.
---

A bug in the tax calculation was deployed at 00:02:30 and fixed an hour later.
Every order since 00:02:30 has to be recalculated, and none before: those were
right, and recalculating them sends customers a second invoice. You know the
time. The consumer works in offsets, and offsets differ per partition.

## From a time to an offset

Every record carries a **timestamp** (by default the time the producer created
it, in ms since the epoch). The broker keeps a time index per partition, so it
can answer "what is the first offset whose timestamp is at or after T?". The
Admin API calls it `OffsetSpec.forTimestamp(ts)`: "the earliest offset whose
timestamp is greater than or equal to the given timestamp in the corresponding
partition".

```text
p0:  offset  0  ...  51       52       53  ...
     time   00:00 ... before   02:30    after
                               ^ forTimestamp(02:30) = 52
p1:  forTimestamp(02:30) = 55     p2: = 43   (this lab's run)
```

A consumer asks the same question with `offsets_for_times()`. It takes a list of
`TopicPartition`s whose `offset` field holds the **timestamp**, and returns the
same partitions with `offset` replaced by the answer. A partition with no record
at or after the time comes back with offset `-1`, which librdkafka treats as
"the end": exactly right, there is nothing to replay there.

The place to do it is the assignment callback, before reading starts:

```python
def on_assign(consumer, partitions):
    for p in partitions:
        p.offset = replay_ms
    consumer.assign(consumer.offsets_for_times(partitions, timeout=10))
```

Calling `assign()` inside `on_assign` with offsets set starts each partition
there instead of at the committed offset.

To move a group that is not running, the CLI does the same:
`kafka-consumer-groups.sh --reset-offsets --to-datetime`, in the next lesson.

## Common traps

- **Passing the timestamp to `seek()` as an offset.** An offset of
  1767225750000 is past the end of any partition.
- **One offset for all partitions.** Each partition reached 00:02:30 at a
  different offset.
- **Seconds instead of milliseconds.** `datetime.timestamp()` returns seconds;
  Kafka timestamps are milliseconds. A time in seconds is in January 1970, so
  everything gets replayed.

## Try it

`orders` holds 300 orders written one second apart from 2026-01-01 00:00:00 UTC.
`REPLAY_FROM` in the environment holds the incident's start. Make the consumer
start each partition at the first order written at or after that time.

### What to look for

The output prints one starting offset per partition, all different. The sink
holds the 150 orders from 00:02:30 on and nothing earlier.
