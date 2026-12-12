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

A shop writes three events per order to `order-events`: `created`, `paid` and
`shipped`. Downstream, six consumers share the topic's six partitions. One day
shipping logs "order-7 shipped before it was paid". Nothing is broken in
Kafka: the events of order-7 went to different partitions, were read by
different consumers at different speeds, and arrived out of order.

Kafka keeps order **within one partition**: records are read in the order they
were appended. Across partitions there is no order at all. So the question
"will these two events stay in order?" becomes "will they land on the same
partition?", and the producer decides that from the record's **key**.

```text
key "order-7" --hash--> 2   so   p2: ... order-7 created
                                     ... order-7 paid
                                     ... order-7 shipped
```

The producer hashes the key bytes and takes the result modulo the number of
partitions. The Java client's `BuiltInPartitioner` computes
`Utils.toPositive(Utils.murmur2(serializedKey)) % numPartitions`. The Python
client (librdkafka) uses its own default hash, CRC32 based, but with the same
rule: same key, same partition count, same partition. A record with **no key**
is spread out instead: librdkafka sticks to a random partition for a few
milliseconds of traffic, then moves on, so events produced a moment apart can
land anywhere.

```python
producer.produce(kafkalab.topic("order-events"), key=e["order_id"], value=json.dumps(e))
```

The key is the thing whose events must stay in order. For order events that
is the order id: all of one order's events hash together, and different orders
still spread over the six partitions so the consumers share the load.

## Common traps

- **No key.** It looks fine in a test that produces three events in one
  millisecond (they stick to one partition) and breaks in production, where
  events of one order arrive seconds apart.
- **Keying by the wrong field.** Keying by `status` puts every `paid` event on
  one partition and every `shipped` event on another: three keys, three hot
  partitions, and an order's events still split up.
- **Assuming the topic is ordered.** Only a partition is. A consumer that reads
  several partitions interleaves them.

## Try it

The starter produces 60 events for 20 orders, interleaved and about 50 ms
apart, to a six-partition topic. Make each order's events land on one
partition, in the order they were produced.

### What to look for

The run's panel shows the events spread over all six partitions, yet any one
order id appears on a single partition only, with `seq` 0, 1, 2 in offset
order.
