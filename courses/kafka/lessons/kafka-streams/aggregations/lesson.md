---
title: Counting and aggregating
summary: Keep a running revenue total per tenant in a KTable backed by a named state store and its changelog.
kind: code
stage: happy
minutes: 9
concepts: [ktable-state]
assumes: [Your first topology]
sources:
  - target/kafka-4.3.2-src/streams/src/main/java/org/apache/kafka/streams/kstream/KTable.java
  - target/kafka-4.3.2-src/streams/src/main/java/org/apache/kafka/streams/state/internals/RocksDBStore.java
kafka:
  topics:
    - name: payments
      partitions: 3
      seed:
        count: 40
        key: "{['acme', 'globex', 'initech', 'hooli'][i % 4]}"
        value: {order_id: "o-{i}", amount_cents: "{500 * (i % 4 + 1) + 13 * i}"}
    - {name: revenue, partitions: 3}
runtime: {language: java, timeout: 60}
hints:
  - "`count()` is one kind of aggregation. Which method lets you say how each payment changes the total?"
  - An aggregation needs a starting value and a function from (key, record, total so far) to the new total.
  - "`Materialized.as(name)` names the store; the changelog topic is named after it."
checks:
  - id: acme
    type: records
    title: "acme's revenue reaches 7340 cents"
    topic: revenue
    where: {key: acme, value: 7340}
    fail: "No record on `revenue` says `acme` = 7340."
    pass: "`revenue` reaches `acme` = 7340."
  - id: hooli
    type: records
    title: "hooli's revenue reaches 22730 cents"
    topic: revenue
    where: {key: hooli, value: 22730}
    fail: "No record on `revenue` says `hooli` = 22730."
    pass: "`revenue` reaches `hooli` = 22730."
  - id: no-overshoot
    type: records
    title: No total goes past the largest tenant's revenue
    topic: revenue
    where: {value: {gt: 22730}}
    count: 0
    fail: "Some totals on `revenue` are higher than any tenant's payments add up to."
    pass: "No total overshoots."
  - id: changelog
    type: topic
    title: The store is named `revenue-store` and backed by a compacted changelog
    topic: app-revenue-store-changelog
    config: {cleanup.policy: compact}
    pass: "`app-revenue-store-changelog` exists and is compacted."
---

The finance dashboard wants revenue per tenant, live. The payments topic is keyed by
tenant, so all of one tenant's payments are on one partition, in order. What you
need is a running total per key: something that remembers the total so far, adds each
payment, and survives a restart.

## From a stream to a table

A `KStream` is a sequence of events: each payment is a fact on its own. A **KTable** is
a changelog view: one current value per key, and each new record for a key replaces
the old one. Aggregating turns the first into the second:

```text
payments (KStream)          groupByKey + aggregate        revenue (KTable)
acme  {amount_cents: 500}  -------------------------->   acme  500
acme  {amount_cents: 552}  -------------------------->   acme  1052
globex{amount_cents: 1013} -------------------------->   globex 1013
```

`groupByKey()` groups by the existing key, so no data moves between partitions.
`count()`, `reduce()` and `aggregate()` then keep one value per key:

```java
KTable<String, Long> revenue = payments.groupByKey()
    .aggregate(() -> 0L,                                  // the initializer
               (tenant, payment, total) -> total + ...,   // the aggregator
               Materialized.<String, Long, KeyValueStore<Bytes, byte[]>>as("revenue-store")
                   .withKeySerde(Serdes.String()).withValueSerde(Serdes.Long()));
revenue.toStream().mapValues(t -> Long.toString(t)).to(...);
```

## Where the total lives

The totals are kept in a **state store**, a local key-value store; by default it is
RocksDB, an embedded database on disk under `state.dir`. Every change to the store is
also written to a **changelog topic**, `<application.id>-<store>-changelog`, which is
compacted: Kafka keeps the latest value per key. When the app restarts on another
machine, it rebuilds the store by reading the changelog, so the totals survive losing
the disk.

A store you do not name gets a generated name like
`KSTREAM-AGGREGATE-STATE-STORE-0000000001`, which changes when the topology changes.
`Materialized.as("revenue-store")` gives it a stable one, and the changelog becomes
`run-<id>.app-revenue-store-changelog` on this lab.

`toStream()` turns the table's updates back into a stream so you can write them to a
topic. Each output record is the total for one tenant at that moment, so a consumer
that keeps the latest value per key has the current revenue.

## Common traps

- Counting instead of summing. `count()` gives the number of payments, which looks
  plausible on a dashboard.
- Leaving the store unnamed. It works today, and the next topology change starts the
  totals from zero.
- Writing the `Long` totals with `Serdes.Long()` to a topic whose readers expect text.

## Try it

The starter counts payments. Change it to sum `amount_cents` per tenant (the helper
`cents(payment)` reads it), in a store named `revenue-store`.

### What to look for

One or more records per tenant on `revenue`, the last one at the tenant's total: the four tenants
range from 7340 to 22730 cents. The run's cluster view shows the changelog topic next
to `payments` and `revenue`.
