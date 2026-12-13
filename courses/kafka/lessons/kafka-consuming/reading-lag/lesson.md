---
title: Reading consumer lag
summary: Compute each partition's lag for a consumer group from the Admin API, the way kafka-consumer-groups.sh does.
kind: code
stage: happy
minutes: 7
concepts: [consumer-lag]
assumes: [The poll loop]
sources:
  - target/kafka_2.13-4.3.2/bin/kafka-consumer-groups.sh
  - target/confluent_kafka-2.16.2/src/confluent_kafka/admin/__init__.py
kafka:
  topics:
    - name: orders
      partitions: 4
      seed: {count: 400, key: "o-{i}", value: {order_id: "o-{i}"}, partition: "{i % 4}"}
  groups:
    - {name: payments, commit: {orders: {0: 100, 1: 37, 2: 99}}}
runtime:
  timeout: 30
hints:
  - "Lag is a difference of two offsets per partition. You have one of them already; which call gives the other?"
  - "Partition 3 has no committed offset at all. How many records does the group still have to read there?"
checks:
  - id: lag
    type: report
    title: The lag you printed matches the cluster, partition by partition
    fact: lag
    topic: orders
    group: payments
    field: lag
    pass: "Every partition's lag matches: 0, 63, 1 and 100, 164 in total."
  - id: clean
    type: exit
    title: The program exits cleanly
---

"Is `payments` falling behind?" asks the on-call engineer. The executive
dashboard shows a single summed number—`164`—which tells you almost nothing. Is
every partition ~40 records behind and draining steadily, or is one single
partition stuck at 100 records behind while the other three sit at zero?

To diagnose real consumer problems, you always inspect lag **per partition**.

## How lag is calculated

For any given partition, **consumer lag** is the number of unread records
between where the group last committed and the current end of the log:

```text
lag = log end offset (high watermark) - committed offset

partition 1:  [0] ... [36] [37] ... [99] | 100
                           ^committed      ^log end
              lag = 100 - 37 = 63
```

Notice there is no `- 1` anywhere in that formula, because both numbers use the
same "next offset" convention:

- **Log end offset (high watermark)**: the offset that will be assigned to the
  *next* record written to the partition (one past the last existing record).
- **Committed offset**: the offset of the *next* record the consumer group will
  read (one past the last record it finished).

When a group has caught up completely on a 100-record partition (`0..99`), its
committed offset is `100` and the log end offset is `100`, giving `100 - 100 = 0`.

## Reading both halves from the Admin API

The CLI command `kafka-consumer-groups.sh --describe --group payments` prints
`CURRENT-OFFSET`, `LOG-END-OFFSET`, and `LAG` for every partition (showing `-`
if a partition has no committed offset yet). Under the hood, it makes the same
two calls available in Python's `AdminClient`:

```python
# 1. Committed offsets for the group
res = admin.list_consumer_group_offsets(
    [ConsumerGroupTopicPartitions(group)]
)[group].result(15)
# res.topic_partitions: TopicPartition(topic, partition, offset)

# 2. Log end offsets (high watermarks) for every partition
futures = admin.list_offsets({
    TopicPartition(topic, p): OffsetSpec.latest()
    for p in partitions
})
# each future resolves to an object with .offset
```

Walk through what happens for a partition that the group has **never committed**
(for example, a new partition or one a consumer has not touched yet): it is
either absent from `list_consumer_group_offsets` or carries a negative offset.
To get the full list of partitions on the topic, inspect topic metadata (or
`describe_topics`) instead of iterating only over the keys that already have a
commit. For a group that reads from the beginning, an uncommitted partition's
lag is the full distance from the log start (`0` here) to the log end.

> [!NOTE]
> Lag measures **records**, not **time**. A lag of 100 records is invisible if
> your consumer processes 500 records per second, but it is a 100-minute outage
> if each record takes a minute to process. Pair record lag with a processing
> rate or oldest-record timestamp alert in production.

## Common traps

- **Querying `OffsetSpec.earliest()` instead of `OffsetSpec.latest()`.**
  `earliest()` returns the log start offset (usually `0`), not the high
  watermark—subtracting committed from `0` gives nonsense negative numbers.
- **Adding a `- 1` adjustment.** Because both log end offset and committed
  offset point one past the last record, subtracting `1` makes a completely
  caught-up partition report a lag of `-1`.
- **Iterating only over partitions that have a committed offset.** If you loop
  over `committed.keys()`, any partition the group has never committed simply
  vanishes from your report—even though it often has the largest backlog of
  all.

## Try it

`orders` has four partitions holding 100 records each (`0..99`). The `payments`
group has committed offsets on three of those partitions and has never
committed on the fourth.

Complete the starter so it fetches the high watermark for all four partitions,
computes the lag for every partition (including the uncommitted one), and
prints a single JSON line with `lag` (mapping each partition number to its lag)
and `total`.

### What to look for

Your JSON output should contain four partition entries (`0` through `3`) whose
lags sum to `164`. You can cross-check any partition against the topic offsets
and group commits shown in the run panel.
