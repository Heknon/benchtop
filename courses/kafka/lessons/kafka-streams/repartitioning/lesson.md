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

The previous lesson had it easy: payments were already keyed by tenant. `orders` is
keyed by order id, which is right for everything that follows one order, and wrong for
revenue per tenant. One tenant's orders are spread over all three partitions, and
each partition is processed by a different task, possibly on a different machine. No
single task sees all of a tenant's orders, so no task can hold its total.

## Moving records to the right partition

Streams solves this by writing the records back to Kafka with the new key, into a
**repartition topic**, and reading them again. Murmur2 partitioning by the new key
sends every record of one tenant to one partition of that topic, so one task holds
each tenant's total:

```text
orders (key = order id)  repartition topic (key = tenant)
p0: o-0 acme, o-3 hooli --+-> p0: hooli, hooli, ...
p1: o-1 hooli, o-4 acme --+-> p1: acme, acme, ...
p2: o-2 initech ...     --+-> p2: globex, initech, ...
                                  |
                                  v  aggregate per tenant
```

Any operation that may change the key marks the stream: `groupBy`, `selectKey`, `map`,
`flatMap`. The next key-based operation (an aggregation or a join) then inserts the
repartition step. `groupBy(mapper, grouped)` does both at once:

```java
.groupBy((orderId, order) -> tenant(order), Grouped.with("by-tenant", Serdes.String(), Serdes.String()))
```

When the app starts, the `StreamsPartitionAssignor` creates each repartition topic,
named `<application.id>-<name>-repartition`, with as many partitions as the source
topics it is fed from. Without a name the middle part is generated
(`KSTREAM-AGGREGATE-STATE-STORE-0000000003`) and changes when the topology does, as the
store names did. Streams purges what it has consumed from repartition topics, so they
do not grow without bound.

## Common traps

- `groupByKey()` on a stream keyed by something else. The app runs and the totals are
  per order: every one a single order's amount.
- `selectKey(...).groupByKey()` with no name. It repartitions correctly, under a name
  that changes with the next edit, taking the store and its state with it.
- Re-keying when the data is already partitioned by the right key. Every record then
  crosses the network twice for nothing.

## Try it

The starter groups by the existing key. Group by tenant (the helper `tenant(order)`
reads it) and name the grouping `by-tenant`.

### What to look for

Four keys on `tenant-revenue`, the tenants, with totals from 6260 to 13970 cents. The
cluster view lists `app-by-tenant-repartition` with three partitions next to the
store's changelog.
