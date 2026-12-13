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
      seed: {count: 300, key: "o-{i}", value: {order_id: "o-{i}"}, timestamp: "{1767225600000 + i * 1000}"}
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

A tax-calculation bug rolled out at `00:02:30 UTC` and was patched an hour
later. Every order written from `00:02:30` onward needs its tax recalculated,
but nothing before that timestamp—reprocessing earlier orders would email
customers duplicate invoices.

You know the exact wall-clock time the bug started, but Kafka consumers read by
**offset**, and every partition reached `00:02:30` at a different offset.

## Turning a timestamp into offsets

Every Kafka record carries a **timestamp** in milliseconds since the Unix epoch
(by default, the time the producer created the record). Alongside the log
segments on disk, each broker maintains a per-partition **time index** so it
can quickly answer: *"What is the earliest offset in this partition whose
timestamp is at or after T?"*

```text
p0:  offset   0 ... 51      52      53 ...
     time  00:00 .. <2:30   02:30   >2:30
                            ^ first offset >= 02:30 is 52

p1:  first offset >= 02:30 is 55
p2:  first offset >= 02:30 is 43
```

Because keys distribute unevenly across partitions, the matching offset differs
from partition to partition.

## Seeking inside `on_assign`

A `Consumer` queries the broker's time index with `offsets_for_times()`. This
API has one quirky convention worth remembering: you pass in a list of
`TopicPartition` objects with the **timestamp in milliseconds** placed in each
partition's `offset` field. The broker returns the same list with each `offset`
replaced by the matching log offset.

If a partition has no record at or after that timestamp, the returned offset is
`-1` (`OFFSET_INVALID`), which librdkafka interprets as "start at the end"—the
right behavior when there is nothing to replay on that partition.

The cleanest place to resolve timestamps and position the consumer is inside
the `on_assign` callback, right before fetching begins:

```python
def on_assign(consumer, partitions):
    for p in partitions:
        p.offset = replay_ms
    resolved = consumer.offsets_for_times(partitions, timeout=10)
    consumer.assign(resolved)
```

Walk through what happens when the group assigns partitions to your consumer:

1. `on_assign` receives the newly assigned `TopicPartition` list.
2. You set `p.offset = replay_ms` (milliseconds since epoch) on every
   partition.
3. `offsets_for_times()` asks the broker for the first offset at or after
   `replay_ms` on each partition.
4. `consumer.assign(resolved)` tells the client to start fetching each
   partition at its resolved offset instead of the group's committed offset.

> [!TIP]
> Calling `assign()` with explicit offsets in `on_assign` is ideal for a
> one-off replay job. If you instead want to permanently rewind a stopped
> production consumer group's committed offsets, use
> `kafka-consumer-groups.sh --reset-offsets --to-datetime` (covered in the next
> lesson).

## Common traps

- **Passing the timestamp directly to `seek()` or `assign()` as an offset.** A
  Unix timestamp in milliseconds (like `1767225750000`) is trillions of offsets
  past the end of the partition, causing an out-of-range reset instead of a
  time-based seek.
- **Reusing one partition's offset for all partitions.** Each partition has its
  own independent offset sequence; always resolve timestamps per partition.
- **Passing seconds instead of milliseconds.** Python's `datetime.timestamp()`
  returns seconds. Multiplying by `1000` is mandatory—forgetting it asks Kafka
  for a date in January 1970 and replays the entire topic from offset `0`.

## Try it

`orders` holds 300 orders written one second apart starting at
`2026-01-01T00:00:00Z`. The environment variable `REPLAY_FROM` gives the
incident start time (`2026-01-01T00:02:30Z`), already parsed into `replay_ms`
in the starter.

Update `on_assign` in the starter so each partition begins at the first order
written at or after `replay_ms` instead of offset `0`.

### What to look for

Every partition should start at a different offset (printed if you log the
resolved list), and the sink should receive the 150 orders written at or after
`00:02:30`—each once, with zero earlier orders.
