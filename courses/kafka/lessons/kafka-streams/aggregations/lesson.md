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

The finance dashboard needs live revenue per tenant. Your `payments` topic is already
keyed by tenant name, so all payments for a given tenant arrive on the same partition
in order. Stateless operators like `filter` and `mapValues` only see one record at a
time—they forget everything as soon as a record passes through. To maintain a running
total per tenant that survives application restarts and machine failures, you need
**stateful processing**.

## KStream vs KTable: events vs current state

Kafka Streams models two complementary views of data:

- A **`KStream`** is an immutable log of events. Every record is a new fact ("tenant
  `globex` paid 1013 cents").
- A **`KTable`** is a changelog of current state—like a database table where each key
  has at most one current value, and every new record for that key overwrites the
  previous value.

Aggregating folds a stream of events into a table of current totals:

```text
payments (KStream)                revenue (KTable)
globex  {amount_cents: 1013}  ->  globex  1013
hooli   {amount_cents: 2026}  ->  hooli   2026
globex  {amount_cents: 1065}  ->  globex  2078
          groupByKey + aggregate
```

Because `payments` is already keyed by tenant, calling `groupByKey()` groups records
in place without shuffling data across the network. From a `KGroupedStream` you can
call `count()`, `reduce()`, or the general-purpose `aggregate()`:

```java
KTable<String, Long> revenue = payments.groupByKey()
    .aggregate(
        () -> 0L,                                 // initial total for a new key
        (tenant, payment, total) -> total + ...,  // fold each payment into total
        Materialized.<String, Long, KeyValueStore<Bytes, byte[]>>as("revenue-store")
            .withKeySerde(Serdes.String())
            .withValueSerde(Serdes.Long()));

revenue.toStream()
    .mapValues(total -> Long.toString(total))
    .to(System.getenv("TOPIC_REVENUE"),
        Produced.with(Serdes.String(), Serdes.String()));
```

Step by step:
1. The **initializer** (`() -> 0L`) supplies the starting value the first time a key
   is seen.
2. The **aggregator** receives `(key, newValue, currentAggregate)` and returns the
   updated total.
3. **`Materialized.as("revenue-store")`** names the local state store and sets its key
   and value serdes.
4. **`.toStream()`** converts the table's updates back into a stream of change records
   so you can publish them to `revenue`. Downstream consumers that keep the latest
   value per key always have the current revenue.

## Where the state actually lives

Running totals are stored locally in an embedded **RocksDB** key-value store on disk
under `state.dir`. Local disk reads and writes keep aggregation fast—microseconds,
with no remote database round-trips.

To make that local state fault-tolerant, every write to RocksDB is also appended to a
compacted internal **changelog topic** named `<application.id>-<store-name>-changelog`.
Log compaction tells Kafka to retain the latest value for every key indefinitely. If
the process dies and another instance takes over the partition, Kafka Streams replays
the changelog topic into a fresh local RocksDB store before resuming processing.

> [!IMPORTANT]
> Always name stateful stores with `Materialized.as("...")`. An unnamed store gets an
> auto-generated name like `KSTREAM-AGGREGATE-STATE-STORE-0000000001`. Adding a single
> `filter` upstream later shifts that number, creating a brand-new empty store and
> resetting all your totals to zero.

## Common traps

- **Using `count()` instead of `aggregate()`.** `count()` tallies the *number* of
  payments per tenant rather than summing `amount_cents`. Both produce plausible
  positive numbers, so the bug is easy to miss if you do not check the magnitudes.
- **Leaving the store unnamed.** The app works on the first deploy, then silently
  starts from zero on the next topology edit because the generated store name changed.
- **Writing `Long` values with `Serdes.Long()` to a text topic.** `Serdes.Long()`
  emits 8 raw binary bytes; downstream readers expecting decimal text will see garbled
  data unless you convert with `Long.toString(...)` and use `Serdes.String()`.

## Try it

The starter currently counts payments instead of summing them. Update it to sum
`amount_cents` per tenant (using the provided `cents(payment)` helper) and materialize
the state in a store named `revenue-store`.

### What to look for

Inspect `revenue` in the cluster view: each of the four tenants should emit one or
more updates, ending at totals between 7340 and 22730 cents. You should also see the
compacted changelog topic `app-revenue-store-changelog` alongside `payments` and
`revenue`.

