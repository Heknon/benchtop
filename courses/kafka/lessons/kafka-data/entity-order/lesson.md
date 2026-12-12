---
title: Keeping an entity's events in order
summary: Put every event of an order on one topic, keyed so a consumer sees each order's events in the order they happened.
kind: code
stage: failure
minutes: 8
concepts: [event-design, partition-ordering]
assumes: [Keys choose partitions]
sources:
  - target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/clients/producer/internals/BuiltInPartitioner.java
  - target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/common/config/TopicConfig.java#CLEANUP_POLICY_CONFIG
kafka:
  topics:
    - {name: order-events, partitions: 6}
runtime:
  timeout: 30
hints:
  - Open the run's panel and find the four events of one order. On how many partitions are they?
  - Two consumers in one group read different partitions at different speeds. What can a consumer of `packed` know about `paid` if they sit on different partitions?
  - The key is what picks the partition. Which field identifies the thing whose history must stay in order?
checks:
  - id: all
    type: records
    title: "`order-events` holds all 120 events"
    topic: order-events
    count: 120
    pass: "`order-events` holds the 120 events."
  - id: keyed
    type: records
    title: Events are keyed by the order they belong to
    topic: order-events
    keyed: true
    keys: 30
    hint: The file describes 30 orders.
    pass: The events carry 30 distinct keys, one per order.
  - id: placement
    type: records
    title: All of an order's events are on one partition
    topic: order-events
    one_partition_per_key: true
    pass: Every key has all its events on a single partition.
  - id: order
    type: records
    title: Within each order, events are in the order they happened
    topic: order-events
    ordered_by: seq
    pass: For every key, `seq` only goes up in the log.
  - id: clean
    type: exit
    title: The program exits cleanly
---

Fulfilment reads `order-events` with four consumers in one group. Every few minutes
it logs `packed before paid` for an order and parks it for a human to look at. The
producer writes the events in the right order, and Kafka keeps order. Both are true,
and the errors keep coming.

Kafka keeps order **within a partition**. A topic with six partitions is six
independent logs, read by different consumers at different speeds. If an order's
`paid` lands on partition 2 and its `packed` on partition 5, nothing relates the two:
the consumer of partition 5 can process `packed` while `paid` is still waiting behind
a backlog on partition 2.

```text
 key = event id                 key = order id
 p2: ... o-6015:paid ...        p4: o-6015:created
 p5: o-6015:packed  <- first    p4: o-6015:paid
 p0: o-6015:created             p4: o-6015:packed
                                p4: o-6015:shipped
```

The partitioner picks the partition from the **key**: the same key always goes to the
same partition, as long as the partition count does not change. So the key is a
design decision: it should name the thing whose events must stay in order. For order
events that is the order id. A unique event id spreads load perfectly and throws
ordering away; a tenant id keeps order but piles a big tenant onto one partition.

The same reasoning decides how many topics to use. `order-created`, `order-paid` and
`order-shipped` as separate topics look tidy, but order across topics does not exist
at all: one topic per entity type, with the event type as a field, keeps an entity's
history in one sequence. Such a topic keeps its history under `cleanup.policy=delete`;
compacting it would leave only the last event of each order.

```python
producer.produce(topic, key=event["order_id"], value=json.dumps(event))
```

## Common traps

- Keying by a unique event id or by nothing "to balance the partitions". Load
  balances; per-entity order is gone.
- One topic per event type. A consumer of several topics sees their records
  interleaved in whatever order its fetches return.
- Changing the partition count of a keyed topic later. New records for a key can
  land on a different partition than its old ones.

## Try it

The starter writes 120 events of 30 orders from `events.jsonl`, keyed by event id.
Key them so each order's events stay in order for any consumer of the topic.

### What to look for

Thirty distinct keys, every order on a single partition, and its `seq` values rising
from 0 to 3 in the log.
