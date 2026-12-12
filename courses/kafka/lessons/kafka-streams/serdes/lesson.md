---
title: Serdes everywhere
summary: Fix an item count that dies at startup asking for a key serde, and see every place Streams serializes data.
kind: code
stage: failure
minutes: 7
concepts: [streams-serdes]
assumes: [Your first topology]
sources:
  - target/kafka-4.3.2-src/streams/src/main/java/org/apache/kafka/streams/StreamsConfig.java#DEFAULT_KEY_SERDE_CLASS_CONFIG
  - docs/evidence/StreamsMissingSerde.java
kafka:
  topics:
    - name: order-lines
      partitions: 3
      seed: {count: 24, key: "o-{i}", value: "{['widget gadget', 'widget gizmo widget', 'widget', 'gadget'][i % 4]}"}
    - {name: item-counts, partitions: 3}
runtime: {language: java, timeout: 60}
hints:
  - Read the first exception in the output. Which store does it name, and which serde is it missing?
  - "`groupBy` writes every record to an internal topic before it counts. What does Streams need to write a record?"
  - The counts are `Long`s. Look at the bytes a `Long` serde writes and what the readers of `item-counts` expect.
checks:
  - id: running
    type: output
    title: The app reaches RUNNING and does not fail
    regex: "-> RUNNING"
    not_regex: "-> ERROR|stream thread died"
    fail: "The app did not stay up: its stream thread died or it went to ERROR (see the output)."
    pass: "The app reached RUNNING and stayed up."
  - id: widget
    type: records
    title: "`widget` is counted 24 times"
    topic: item-counts
    where: {key: widget, value: 24}
    fail: "No record on `item-counts` says `widget` = 24 as a number in text."
    pass: "`item-counts` reaches `widget` = 24."
  - id: gadget
    type: records
    title: "`gadget` is counted 12 times"
    topic: item-counts
    where: {key: gadget, value: 12}
    fail: "No record on `item-counts` says `gadget` = 12 as a number in text."
    pass: "`item-counts` reaches `gadget` = 12."
  - id: gizmo
    type: records
    title: "`gizmo` is counted 6 times"
    topic: item-counts
    where: {key: gizmo, value: 6}
    fail: "No record on `item-counts` says `gizmo` = 6 as a number in text."
    pass: "`item-counts` reaches `gizmo` = 6."
  - id: no-overcount
    type: records
    title: No count goes past its total
    topic: item-counts
    where: {value: {gt: 24}}
    count: 0
    fail: "Some counts on `item-counts` are higher than the number of items on the order lines."
    pass: "No count is higher than its total."
---

An item count over order lines is a classic first aggregation: split each line into
items, group by item, count. The starter does exactly that and compiles, and then the
app stops a second after it starts:

```text
StreamsException: Failed to initialize key serdes for store KSTREAM-AGGREGATE-STATE-STORE-0000000003
Caused by: ConfigException: Please specify a key serde or set one through
StreamsConfig#DEFAULT_KEY_SERDE_CLASS_CONFIG
```

That is the line from `docs/evidence/StreamsMissingSerde.out`, for the same code.

## Where Streams serializes

A **serde** is a serializer and deserializer for one type. Streams needs one every
time data leaves the JVM's memory, and in a stateful app that is more often than the
input and the output:

```text
order-lines                    (serdes from Consumed)
  --> flatMapValues
  --> groupBy --> [repartition topic]   (Grouped)
  --> count   --> [store + changelog]   (Materialized)
  --> item-counts                       (Produced)
```

- `Consumed.with(keySerde, valueSerde)` reads the input.
- `groupBy` picks a new key, so Streams writes every record to a **repartition topic**
  keyed by the item and reads it back. That topic needs serdes too: `Grouped.with(...)`.
- `count()` keeps its counts in a **state store** backed by a changelog topic. Its key
  serde comes from the grouping, its value serde is `Long` automatically, and
  `Materialized.with(...)` overrides them.
- `Produced.with(...)` writes the output.

Any of these left out falls back to `default.key.serde` and `default.value.serde`.
In Kafka 4.3 those have no default, so the first store or topic that needs one fails
when the stream thread starts, not when the code compiles. Setting both defaults to
`Serdes.StringSerde` also works, as long as every type in the topology really is a
string.

## Common traps

- Fixing only the output. `Produced.with` covers `item-counts`, not the repartition
  topic in the middle.
- Writing the counts with `Serdes.Long()`. That is 8 raw bytes per value, which a
  consumer expecting text or JSON cannot read; this topic's readers expect the number
  as text.
- Setting a default serde for a type that is wrong somewhere else in the topology. The
  error then comes later, as a `ClassCastException` on the first record.

## Try it

Run the starter and read the exception. Give the grouping its serdes, and make sure
the counts reach `item-counts` as text.

### What to look for

`state REBALANCING -> RUNNING` and no `stream thread died`. The 24 order lines hold 24
`widget`, 12 `gadget` and 6 `gizmo`. `item-counts` may hold more than three records:
the count is a stream of updates, and each record is the count at that moment.
