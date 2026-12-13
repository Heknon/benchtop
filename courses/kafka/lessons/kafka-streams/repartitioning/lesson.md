---
title: Re-keying and repartition topics
summary: Total revenue per tenant from orders keyed by order id, and give the repartition topic that makes it possible a stable name.
kind: code
stage: failure
minutes: 9
concepts: [repartitioning]
assumes: [Counting and aggregating]
sources:
  - target/kafka-4.3.2-src/streams/src/main/java/org/apache/kafka/streams/processor/internals/StreamsPartitionAssignor.java
  - target/kafka-4.3.2-src/streams/src/main/java/org/apache/kafka/streams/kstream/KStream.java
kafka:
  topics:
    - name: orders
      partitions: 3
      seed:
        count: 40
        key: "o-{i}"
        value: {order_id: "o-{i}", tenant: "{['acme', 'globex', 'initech', 'hooli'][(i * 3) % 4]}", amount_cents: "{250 * (i % 4 + 2) + 7 * i}"}
    - {name: tenant-revenue, partitions: 3}
runtime: {language: java, timeout: 60}
hints:
  - Look at the keys on `tenant-revenue`. What is the app grouping by?
  - "`groupByKey` keeps the record's key; another grouping method takes a function that picks a new one."
  - "`Grouped` takes a name as well as serdes. The internal topic is named after it."
checks:
  - id: per-tenant
    type: records
    title: "`tenant-revenue` is keyed by tenant, not by order"
    topic: tenant-revenue
    where: {key: "~^o-"}
    count: 0
    fail: "`tenant-revenue` holds totals keyed by order id."
    pass: "Every total on `tenant-revenue` is keyed by a tenant."
  - id: globex
    type: records
    title: "globex's revenue reaches 13970 cents"
    topic: tenant-revenue
    where: {key: globex, value: 13970}
    fail: "No record on `tenant-revenue` says `globex` = 13970."
    pass: "`tenant-revenue` reaches `globex` = 13970."
  - id: acme
    type: records
    title: "acme's revenue reaches 6260 cents"
    topic: tenant-revenue
    where: {key: acme, value: 6260}
    fail: "No record on `tenant-revenue` says `acme` = 6260."
    pass: "`tenant-revenue` reaches `acme` = 6260."
  - id: named
    type: topic
    title: The repartition topic is `app-by-tenant-repartition`
    topic: app-by-tenant-repartition
    partitions: 3
    pass: "`app-by-tenant-repartition` exists, with as many partitions as `orders`."
---

In the aggregations lesson, `payments` was already keyed by tenant, so all payments
for one tenant naturally landed on the same partition. Real-world topics rarely match
every downstream query: `orders` is keyed by `order_id` (ideal for tracking an order's
lifecycle), which means a single tenant's orders are scattered across all three
partitions.

Because each partition is processed by a separate task—potentially on a different
machine with its own local RocksDB store—no single task sees all of a tenant's
orders. If you aggregate directly on `orders`, you cannot compute a tenant total.

## Why changing a key requires a repartition topic

To aggregate by tenant, Kafka Streams must first shuffle records so that every order
belonging to the same tenant arrives at the same partition. It does this by writing
the re-keyed records to an internal **repartition topic** and reading them back in a
downstream sub-topology. Kafka's default murmur2 partitioner hashes the new key
(tenant), guaranteeing that every record for a given tenant lands on one partition:

```text
orders (key = order_id)     repartition (key = tenant)
p0: o-0 globex, o-3 hooli -+-> p0: hooli, hooli, ...
p1: o-1 hooli, o-4 globex -+-> p1: globex, globex, ...
p2: o-2 initech ...       -+-> p2: initech, ...
                                    |
                                    v  aggregate per tenant
```

Any operator that can change a record's key—`selectKey`, `map`, `flatMap`, or
`groupBy`—sets an internal "repartition required" flag on the stream. Kafka Streams
does not create the repartition topic until a downstream key-based operation (an
aggregation or join) actually needs records grouped by that new key.

`groupBy(keySelector, grouped)` selects the new key and configures the repartition
topic in one call:

```java
orders.groupBy(
        (orderId, order) -> tenant(order),
        Grouped.with("by-tenant", Serdes.String(), Serdes.String()))
    .aggregate(...);
```

At startup, `StreamsPartitionAssignor` creates the internal topic named
`<application.id>-<name>-repartition` with the same partition count as the upstream
source topic. Kafka Streams automatically purges already-consumed offsets from
repartition topics so they do not grow unbounded on disk.

> [!TIP]
> Always pass an explicit name to `Grouped.with("by-tenant", ...)` (or `Grouped.as`).
> Without a name, Streams generates one like
> `KSTREAM-AGGREGATE-STATE-STORE-0000000003-repartition`, which shifts whenever you
> insert or remove an upstream operator.

## Common traps

- **Calling `groupByKey()` when the stream is keyed by the wrong field.** The app
  compiles, starts, and runs without errors—except it computes one "total" per
  `order_id` instead of per tenant.
- **Using `selectKey(...).groupByKey()` without naming the `Grouped` step.** It
  repartitions correctly, but under an auto-generated name that breaks compatibility
  on future topology edits.
- **Re-keying needlessly when the key already matches.** Every repartition serializes
  records, writes them over the network to Kafka brokers, and reads them back—doubling
  network and disk I/O for that stage. Use `groupByKey()` whenever the existing key
  is already what you want.

## Try it

The starter currently groups by the existing `order_id` key. Change it to group by
tenant (using the provided `tenant(order)` helper) and name the grouping `by-tenant`
so the repartition topic gets a stable name.

### What to look for

On `tenant-revenue`, you should see four tenant keys (and no `o-...` order keys) with
totals ranging from 6260 to 13970 cents. In the cluster view, confirm that
`app-by-tenant-repartition` was created with 3 partitions alongside the store's
changelog topic.

