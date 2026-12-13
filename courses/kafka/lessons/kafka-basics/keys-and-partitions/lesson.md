---
title: Keys choose partitions
summary: Key order events by order id so each order's events stay on one partition, in order.
kind: code
stage: happy
minutes: 8
concepts: [keys-partitioning, partition-ordering]
assumes: [Your first records]
sources:
  - target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/common/utils/Utils.java#murmur2
  - target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/clients/producer/internals/BuiltInPartitioner.java
kafka:
  topics:
    - {name: order-events, partitions: 6}
runtime:
  timeout: 30
hints:
  - Open the run's panel and look at which partitions one order's three events landed on.
  - The producer picks a partition from the record's key. What does it do for a record with no key, and what should the key be so that one order always maps to one partition?
checks:
  - id: written
    type: records
    title: "`order-events` holds the 60 events"
    topic: order-events
    count: 60
    pass: "`order-events` holds all 60 events (20 orders, 3 events each)."
  - id: keyed
    type: records
    title: Every event has a key
    topic: order-events
    keyed: true
    pass: All 60 events have a key.
  - id: key-per-order
    type: records
    title: One key per order
    topic: order-events
    keys: 20
    hint: The topic holds events for 20 orders.
    pass: There are 20 distinct keys, one per order.
  - id: one-partition
    type: records
    title: All of an order's events are on one partition
    topic: order-events
    one_partition_per_key: true
    pass: Every key's events sit on exactly one partition.
  - id: in-order
    type: records
    title: Each order's events are in `seq` order on their partition
    topic: order-events
    ordered_by: seq
    pass: Within each partition, every key's events are in `seq` order.
---

An online shop writes three lifecycle events per order to `order-events`:
`created`, `paid`, and `shipped`. Downstream, six consumer instances share the
topic's six partitions so they can keep up with peak traffic. One afternoon,
shipping logs an impossible error: `"order-7 shipped before it was paid"`.

Kafka did not scramble the records. Instead, `order-7`'s three events landed on
different partitions, were fetched by different consumers running at slightly
different speeds, and arrived out of order.

### Ordering lives inside a partition

Kafka guarantees strict append order **only within a single partition**.
Records appended to partition 2 are always read from partition 2 in that exact
sequence. Across *different* partitions, Kafka makes no ordering guarantee at
all — consumers fetch partitions independently and interleave them as batches
arrive.

That turns the ordering question into a routing question: *"Will these two
events land on the same partition?"* The producer answers that using the
record's **key**.

```text
key "order-7" --hash % 6--> p2: [order-7 created]
                                [order-7 paid   ]
                                [order-7 shipped]
key "order-3" --hash % 6--> p5: [order-3 created] ...
```

When you pass a key to `produce()`, the producer hashes the key's bytes and
takes the remainder modulo the topic's partition count. (Java's default
partitioner uses murmur2; Python's `librdkafka` uses a CRC32-based hash by
default — either way, within a client, the same key and the same partition count
always map to the same partition.) Different orders hash to different
partitions, so your six consumers still share the workload evenly while each
individual order stays strictly in sequence.

What if you omit the key (`key=None`)? With no key, the producer spreads
records across partitions for load balancing. Specifically, `librdkafka` uses a
"sticky" strategy: it sends unkeyed records to one randomly chosen partition
for a short batching window (a few milliseconds), then picks a new random
partition. Events for the same order written seconds apart end up scattered.

> [!WARNING]
> Unkeyed records often *look* ordered in fast unit tests because three events
> produced within a millisecond stick to the same batch and partition. In
> production, where `created`, `paid`, and `shipped` happen seconds or minutes
> apart, the sticky window expires and the events split across partitions.

### Keying records in Python

```python
producer.produce(
    TOPIC,
    key=e["order_id"],
    value=json.dumps(e),
)
producer.poll(0)
```

- `key=e["order_id"]` tells the producer which entity needs ordering. Kafka
  encodes the string as UTF-8 bytes, hashes it, and picks the partition before
  enqueueing the record.
- `value=json.dumps(e)` is the event payload itself.
- `producer.poll(0)` briefly services internal delivery callbacks without
  blocking, keeping the producer's internal buffer healthy during loops.

## Common traps

- **Omitting the key.** Leaves routing to the sticky random partitioner, which
  hides the bug in tight loops and breaks ordering as soon as events are spaced
  out in time.
- **Keying by the wrong field.** Keying by `status` (`created`, `paid`,
  `shipped`) creates only 3 keys total: it overloads 3 partitions while leaving
  the others idle, *and* it puts `order-7`'s three events on three different
  partitions — the exact opposite of what you want.
- **Assuming a single consumer restores topic-wide order.** Even if one
  consumer reads all six partitions, it still interleaves records across
  partitions in fetch order, not global write order.

## Try it

`starter.py` generates 60 interleaved events for 20 orders (`created`, `paid`,
`shipped`), sleeping 50 ms between writes to a 6-partition `order-events`
topic. Update the `produce()` call so that every event for a given order lands
on the same partition in `seq` order, while different orders still spread across
the topic.

### What to look for

In the run's panel, events should be distributed across all 6 partitions, yet
every single `order-N` should appear on **one** partition only, with `seq`
values `0`, `1`, `2` in increasing offset order.
