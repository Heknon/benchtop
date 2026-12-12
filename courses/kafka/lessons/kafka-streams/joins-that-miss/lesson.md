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

The enrichment app from the previous lesson was copied to the order platform, where
`orders` is keyed by order id, as it should be for everything that follows one order.
It starts, reaches `RUNNING`, and writes nothing. No exception, no log line. Every
order's customer is on `customers`.

## What a join compares

A stream-table join never reads the stream record's value to find its partner. It
takes the stream record's **key** and looks it up in the table's local store. With
orders keyed `o-17` and customers keyed `c-7`, every lookup misses, and an inner join
drops a record that misses.

There is a second requirement under the first. The table is partitioned too: each
task holds the customers of its partitions only. Even with the right key, an order
must be on the same partition number as its customer. Both topics need the same key,
the same partitioner and the same partition count; the `StreamsPartitionAssignor`
checks the counts at startup and fails with a `TopologyException` when they differ.

## Two ways to fix it

Re-key the stream, so Streams repartitions it by customer id before the join:

```java
orders.selectKey((orderId, order) -> customerId(order))
      .join(customers, App::enrich, Joined.with(Serdes.String(), Serdes.String(), Serdes.String()))
```

`selectKey` marks the stream; the join inserts a repartition topic with as many
partitions as `customers`, so each order lands where its customer is. The output is
keyed by customer id.

Or join a `GlobalKTable`: `builder.globalTable(...)` gives every instance a full copy
of the table, loaded before processing starts, and the join takes a function that
picks the lookup key from each record:

```java
orders.join(globalCustomers, (orderId, order) -> customerId(order), App::enrich)
```

No repartition, and the output keeps the order id as its key; the price is that
every instance stores and reads the whole table. That suits a table of customers or
products, not one that grows with traffic.

## Common traps

- Assuming a join matches on a field because both sides carry it. Only keys count.
- Re-keying the table instead of the stream. A `KTable` keyed by something not unique
  per row loses rows.
- Two topics with the same key but different partitioners. `customers` here is
  written by a Java service, which partitions by murmur2 of the key, the same hash
  Streams uses for the repartition topic. Had it been written with librdkafka's
  default partitioner (Python, C, Go), customer and order would land on different
  partition numbers and the join would miss most keys without an error. This course's
  capstone has that incident.

## Try it

Fix the join so every order is enriched. Either fix is fine.

### What to look for

30 records on `enriched-orders`, 12 of them from gold customers. With the re-key, the
cluster view also shows a repartition topic under `app-`.
