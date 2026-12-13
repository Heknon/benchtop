---
title: Finding a hot partition
summary: Find the partition behind a consumer group's lag and the key that fills it, then write the orders with a key that spreads the load.
kind: task
stage: failure
minutes: 8
concepts: [hot-partitions, consumer-lag]
assumes: [Reading consumer lag]
sources:
  - target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/clients/producer/internals/BuiltInPartitioner.java
  - target/kafka_2.13-4.3.2/bin/kafka-consumer-groups.sh
kafka:
  topics:
    - name: orders
      partitions: 3
      seed:
        count: 600
        key: "{'acme' if i % 10 < 7 else ['globex', 'initech', 'hooli'][i % 3]}"
        value: {order_id: "o-{i}", tenant: "{'acme' if i % 10 < 7 else ['globex', 'initech', 'hooli'][i % 3]}", amount_cents: "{900 + 13 * i}"}
    - {name: orders-v2, partitions: 3}
  groups:
    - {name: dashboard, commit: {orders: start}}
runtime: {timeout: 90}
hints:
  - "`kafka-consumer-groups.sh --describe` shows LAG per partition. Is the backlog spread evenly?"
  - "The console consumer can read one partition (`--partition`) and print keys (`--formatter-property print.key=true`). Count them with `sort | uniq -c`."
  - "A key decides the partition. Which field of an order has many distinct values and still keeps what must stay in order together?"
checks:
  - id: answer
    type: output
    title: The script names the hot partition and its key
    json: {hot_partition: 2, hot_key: acme}
    fail: "The last JSON line printed does not name the partition with the backlog and the key that fills it."
    pass: "Partition 2 holds 420 of the 600 orders (70%), all keyed `acme`."
  - id: rewritten
    type: records
    title: "`orders-v2` holds all 600 orders, keyed"
    topic: orders-v2
    count: 600
    keyed: true
    pass: "`orders-v2` holds the 600 orders, each with a key."
  - id: spread
    type: records
    title: "No partition of `orders-v2` holds more than 40% of the orders"
    topic: orders-v2
    max_partition_share: 0.4
    pass: "The new key spreads the orders: no partition of `orders-v2` holds more than 40%."
---

The `dashboard` consumer group reading `orders` is minutes behind. The team scaled up
from one consumer to three, then to six, and the lag barely moved. One consumer sits
pinned at 100% CPU while the others sit idle.

## Why one hot key defeats horizontal scaling

When a record has a key, the producer hashes that key to pick a partition:

```text
partition = hash(key) % num_partitions
```

Every record with the same key always lands on the same partition — that is how Kafka
guarantees per-key ordering. Meanwhile, within a consumer group, each partition is read by
**at most one consumer at a time**.

Put those two rules together and a single heavy key creates a bottleneck that adding
consumers or partitions cannot fix:

```text
"retail-east"   -> [ P0:  60 msgs ] -> Consumer A (idle)
"retail-west"   -> [ P1: 120 msgs ] -> Consumer B (idle)
"enterprise-hq" -> [ P2: 420 msgs ] -> Consumer C (100% CPU)
                                       Consumer D (idle)
```

That overloaded partition is a **hot partition**. Even if you expand the topic from 3
partitions to 30, every record with that dominant key still hashes to one single partition
and still piles onto one single consumer.

(Unkeyed records behave differently: the producer uses a sticky batch partitioner that
fills one batch on a partition and then switches partitions for the next batch, spreading
volume evenly at the cost of no per-key ordering.)

## Diagnosing a hot partition

Finding the culprit takes two commands.

First, inspect per-partition **lag** (how far a group's committed offset trails the end of
each partition) with `kafka-consumer-groups.sh`:

```sh
kafka-consumer-groups.sh --bootstrap-server "$KAFKA_BOOTSTRAP" \
  --command-config client.properties \
  --describe --group "$GROUP_DASHBOARD"
```

In a balanced topic, lag is roughly even across partitions. A hot partition jumps out
immediately as one row holding the vast majority of the backlog.

Second, read only that partition from the beginning, print its keys, and count them:

```sh
kafka-console-consumer.sh --bootstrap-server "$KAFKA_BOOTSTRAP" \
  --consumer.config client.properties \
  --topic "$TOPIC_ORDERS" --partition <N> \
  --offset earliest --timeout-ms 10000 \
  --formatter-property print.key=true \
  --formatter-property print.value=false \
  | sort | uniq -c | sort -rn
```

## Choosing a key that spreads the load

A healthy partition key has two properties:

1. **High cardinality with balanced volume** — many distinct values, none carrying a
   disproportionate share of traffic.
2. **Scoped to what actually needs ordering** — if each order's lifecycle events only need
   to stay ordered relative to that same order, keying by `order_id` spreads traffic
   across all partitions cleanly.

When you *must* group by a skewed entity (like a giant tenant), appending a static tag
such as `<tenant>-eu` only relocates the hot spot if most traffic comes from one region.
True key salting appends a bounded random or hashed shard (`<tenant>-0` through
`<tenant>-7`) to fan one tenant across multiple partitions, trading away strict single-stream
ordering across all of that tenant's events.

> [!WARNING]
> Changing a topic's partition key changes its ordering guarantee. If a downstream
> consumer relies on seeing all of one tenant's orders in strict chronological sequence,
> switching the key from `tenant` to `order_id` breaks that assumption — always check
> downstream ordering requirements before re-keying.

## Common traps

- **Adding consumers or partitions to fix skewed lag.** If one key generates 70% of
  records, 70% of records still hash into one partition no matter how many partitions or
  consumers exist.
- **Re-keying to another low-cardinality field.** Switching from tenant to `region`,
  `currency`, or `status` leaves only a handful of distinct keys, so traffic still clumps
  onto a few partitions.
- **Dropping the key completely when per-entity ordering still matters.** Null keys
  distribute evenly, but updates for the same order can then land on different partitions
  and be processed out of order.

## Try it

The `dashboard` group has its committed offset at `0` on every partition of `orders`, so
its lag reflects where all 600 seeded orders landed.

1. Inspect the group's per-partition lag and sample the overloaded partition's keys to
   identify the hot partition number and dominant key, then print them as the final JSON
   line `{"hot_partition": <n>, "hot_key": "<key>"}`.
2. Read all 600 orders from `$TOPIC_ORDERS` and write them to `$TOPIC_ORDERS_V2` using a
   key extracted from each order that spreads them evenly across the 3 partitions while
   keeping each JSON value intact.

### What to look for

In `kafka-consumer-groups.sh --describe`, one partition holds 70% of the 600-record
backlog while the other two hold the remaining 30%, and counting keys on that partition
reveals a single dominant tenant. After re-keying by `order_id` into `orders-v2`, each of
the three partitions holds roughly a third of the 600 records (well under the 40% cap).
