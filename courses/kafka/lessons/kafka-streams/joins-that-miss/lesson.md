---
title: Joins that miss
summary: Find why a stream-table join writes nothing although every order has a customer, and fix it with the right key.
kind: code
stage: failure
minutes: 9
concepts: [streams-joins, repartitioning]
assumes: [Joining streams and tables]
sources:
  - target/kafka-4.3.2-src/streams/src/main/java/org/apache/kafka/streams/kstream/KTable.java
  - target/kafka-4.3.2-src/streams/src/main/java/org/apache/kafka/streams/processor/internals/StreamsPartitionAssignor.java
kafka:
  topics:
    - name: customers
      partitions: 3
      # written by the Java customer service: partitioned by murmur2 of the key
      seed: {count: 10, key: "c-{i}", partition: "{[2, 2, 1, 1, 1, 1, 0, 0, 2, 1][i]}", value: {customer_id: "c-{i}", tier: "{['gold', 'silver', 'bronze'][i % 3]}"}}
    - name: orders
      partitions: 3
      seed: {count: 30, key: "o-{i}", value: {order_id: "o-{i}", customer_id: "c-{i % 10}", amount_cents: "{1000 + 50 * i}"}}
    - {name: enriched-orders, partitions: 3}
runtime: {language: java, timeout: 60}
hints:
  - A stream-table join looks the stream record's key up in the table. Print or look at the keys on `orders` and on `customers`.
  - The customer id is in the order's value. How do you make it the key, and what does Streams then have to do before the join?
  - A table that every instance holds in full can be joined on any field of the stream record.
checks:
  - id: every-order
    type: compare
    title: Every order reaches `enriched-orders` exactly once
    topic: orders
    field: order_id
    other: enriched-orders
    fail: "The orders on `enriched-orders` are not the 30 orders on `orders`, one each."
    pass: "All 30 orders reached `enriched-orders`, each once."
  - id: gold
    type: records
    title: Orders from gold customers carry `tier` gold
    topic: enriched-orders
    where: {customer_id: "~^c-[0369]$", tier: gold}
    count: 12
    fail: "The 12 orders from gold customers (c-0, c-3, c-6, c-9) do not all carry `tier` gold."
    pass: "The 12 orders from gold customers carry `tier` gold."
  - id: tiers
    type: records
    title: Every enriched order carries a tier
    topic: enriched-orders
    fields: {tier: "~^(gold|silver|bronze)$"}
    fail: "Some records on `enriched-orders` have no tier, or a tier no customer has."
    pass: "Every enriched order carries its customer's tier."
---

You copy the enrichment topology from the previous lesson into the main order
platform, where `orders` is keyed by `order_id` (as it should be for order tracking).
The app deploys cleanly, transitions to `RUNNING`, and produces... zero records. No
exception, no warning in the logs—even though every single order's customer exists on
the `customers` topic.

## Why the join silently misses every record

Unlike SQL, a Kafka Streams `KStream`–`KTable` join never inspects the record's JSON
value to find a matching foreign key. It takes the stream record's **Kafka key** and
does a direct point lookup in the task's local `KTable` store:

```text
orders (key=o-17)           customers store (keys=c-0..c-9)
  key "o-17"  ---lookup--->   "o-17" not found -> dropped!
```

Because `orders` is keyed by `o-17` while `customers` is keyed by `c-7`, every lookup
misses, and an inner `join` silently drops every unmatched record.

Beneath the key mismatch sits a second requirement: **co-partitioning**. Each task
only holds the subset of `customers` from its assigned partitions. Even if the keys
matched, an order for `c-7` on partition 0 cannot see customer `c-7` sitting on
partition 2. Both topics must share:
- the same key,
- the same partition count (verified at startup by `StreamsPartitionAssignor`, which
  throws `TopologyException` on a mismatch), and
- the same partitioner (not checked at startup—a mismatch silently misses keys).

## Two ways to fix a mismatched join

### Option 1: Re-key the stream (repartition before joining)

Extract `customer_id` as the new key with `selectKey` and join against the `KTable`:

```java
orders.selectKey((orderId, order) -> customerId(order))
    .join(
        customers,
        App::enrich,
        Joined.with(Serdes.String(), Serdes.String(), Serdes.String()));
```

`selectKey` marks the stream as needing a repartition; the `join` automatically
inserts an internal repartition topic with the same partition count as `customers`,
hashing by `customer_id` with murmur2 so every order lands on the exact partition
holding its customer. Trade-off: extra network hop for the repartition topic, and the
output stream is now keyed by `customer_id`.

### Option 2: Join against a `GlobalKTable`

Load `customers` with `builder.globalTable(...)` instead of `builder.table(...)`.
Every instance reads *all* partitions of `customers` into its local store before
processing starts, and `join` accepts a `keyValueMapper` that extracts the lookup key
from any field of the order:

```java
orders.join(
    globalCustomers,
    (orderId, order) -> customerId(order),
    App::enrich);
```

Trade-off: no repartition topic and `orders` keeps its original `order_id` key, at the
cost of storing a full copy of `customers` on every instance. That works well for
bounded reference tables (customers, products, currencies) and poorly for tables that
grow without bound.

> [!NOTE]
> `customers` here was produced by a Java service using Kafka's default murmur2
> partitioner—the exact same hash Kafka Streams uses for repartition topics. If a
> topic was produced by a non-Java client using a different default partitioner (such
> as librdkafka's `consistent_random`), records with identical keys can still land on
> different partitions and silently miss in a `KTable` join.

## Common traps

- **Assuming Kafka Streams joins on a JSON field.** A `KStream`–`KTable` join only
  ever compares record keys.
- **Re-keying the `KTable` instead of the `KStream`.** A `KTable` holds one row per
  key; re-keying it to a non-unique key collapses multiple rows into one and loses
  data.
- **Forgetting `Joined.with(...)` serdes after `selectKey`.** Just like `groupBy`,
  repartitioning before a join crosses a serialization boundary and needs explicit key
  and value serdes.

## Try it

Fix the join in `App.java` so every order is enriched with its customer's tier. Either
approach—re-keying `orders` or switching `customers` to a `GlobalKTable`—works.

### What to look for

All 30 orders appear on `enriched-orders`, including 12 from `gold` customers, and
every record carries a valid `gold`, `silver`, or `bronze` tier. If you chose the
re-key approach, look in the cluster view for the new repartition topic under `app-`.

