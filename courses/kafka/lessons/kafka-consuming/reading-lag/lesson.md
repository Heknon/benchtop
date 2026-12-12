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
      seed: {count: 400, key: "o-{i}", value: '{{"order_id": "o-{i}"}}', partition: "{i % 4}"}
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

The on-call channel asks "is payments behind?" and the dashboard shows a single
number for the whole group. To answer properly you need lag per partition: one
partition far behind is a different problem from all of them a little behind.

## Two offsets per partition

**Lag** is how many records the group has not consumed yet, per partition:

```text
lag = log end offset (high watermark) - committed offset

partition 1:  [0] ... [36] [37] ... [99] | 100
                           ^committed      ^log end
              lag = 100 - 37 = 63
```

- The **log end offset**, or high watermark, is the offset the next record will
  get, so it is one past the last record. `OffsetSpec.latest()` asks for it.
- The **committed offset** is the offset of the next record the group will read,
  also "one past" what it finished. The two line up, so there is no `- 1`.

`kafka-consumer-groups.sh --describe --group payments` prints the same three
columns: `CURRENT-OFFSET` (committed), `LOG-END-OFFSET` and `LAG`. A partition the
group never committed shows `-` there.

In Python the Admin API has both halves:

```python
res = admin.list_consumer_group_offsets([ConsumerGroupTopicPartitions(group)])[group].result(15)
# res.topic_partitions: TopicPartition(topic, partition, offset) per committed partition

futures = admin.list_offsets({TopicPartition(topic, p): OffsetSpec.latest() for p in partitions})
# one future per partition, whose result has .offset
```

A partition with no committed offset is either missing from the first answer or
has a negative offset. What it means depends on the group's
`auto.offset.reset`; for a group that will start at the beginning, every record
on the partition is still to be read.

Lag counts records, not time. A partition with a lag of 100 is fine if 100
records take a second, and a disaster if each one takes a minute.

## Common traps

- **Subtracting from the wrong end.** `OffsetSpec.earliest()` is the log start,
  not the end.
- **An off-by-one.** The high watermark is already one past the last record.
  Subtracting 1 from it reports a fully consumed partition as `-1` behind.
- **Skipping partitions with no commit.** They are often the most behind.

## Try it

The group `payments` has committed offsets on three of the four partitions of
`orders`; each partition holds 100 records. Finish the starter so it prints one
JSON line with `lag`, mapping each partition number to its lag.

### What to look for

Four entries, one per partition, which add up to a total in the low hundreds.
The run's panel shows the topic's offsets and the group's commits, so you can
check one partition by hand.
