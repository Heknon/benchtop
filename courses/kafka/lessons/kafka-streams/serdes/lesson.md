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

Counting how often each item appears across order lines is a classic first
aggregation: split each space-separated line into items, group by item name, and
count. The starter code wires up `Consumed.with(...)` on the input and
`Produced.with(...)` on the output, compiles without a warning, and then crashes a
second after startup:

```text
StreamsException: Failed to initialize key serdes for store
  KSTREAM-AGGREGATE-STATE-STORE-0000000003
Caused by: ConfigException: Please specify a key serde or
  set one through StreamsConfig#DEFAULT_KEY_SERDE_CLASS_CONFIG
```

Why is Kafka Streams asking for a serde when you already provided serdes at both the
input and the output?

## Every boundary where data leaves JVM memory

A **serde** bundles a serializer and a deserializer for one Java type. In a stateless
pipeline (`filter`, `mapValues`), data only crosses the wire at the source and sink
topics. As soon as you add a stateful operation like `groupBy` + `count`, Kafka
Streams has to write data out of JVM heap in the middle of the topology too—to
internal Kafka topics and local RocksDB state stores:

```text
order-lines                 (Consumed: key + value serdes)
  -> flatMapValues          (in memory, no serde needed)
  -> groupBy -> [repart.]   (Grouped: key + value serdes)
  -> count   -> [store+log] (Materialized: key + Long)
  -> mapValues              (in memory: Long -> String)
  -> item-counts            (Produced: key + value serdes)
```

Each boundary has its own configuration object:

- **`Consumed.with(keySerde, valueSerde)`** decodes bytes from the input topic.
- **`Grouped.with(keySerde, valueSerde)`** is required because `groupBy(...)` picks a
  new key (the item name instead of `order_id`). To make sure every occurrence of
  `"widget"` lands on the same task to be counted, Streams writes the re-keyed records
  to an internal **repartition topic** and reads them back. That topic needs serdes.
- **`Materialized.with(keySerde, valueSerde)`** configures the local **state store**
  and its backing changelog topic. By default, `count()` inherits the key serde from
  `Grouped` and uses `Serdes.Long()` for the count value—so if `Grouped` has no key
  serde, the state store fails to initialize.
- **`Produced.with(keySerde, valueSerde)`** encodes bytes written to the output topic.

Whenever a boundary omits explicit serdes, Kafka Streams falls back to
`default.key.serde` and `default.value.serde` in `StreamsConfig`. In Kafka 4.3 those
defaults are intentionally unset so missing serdes fail loudly at startup rather than
silently using the wrong byte format.

> [!TIP]
> Prefer explicit `Consumed`, `Grouped`, `Materialized`, and `Produced` serdes over
> global defaults. Real topologies mix types (`String`, `Long`, JSON/Avro objects)
> across stages, and explicit serdes make every serialization boundary visible in code.

## Common traps

- **Fixing only `Consumed` and `Produced`.** Those cover the outer edges of the
  topology, not the internal repartition topic created by `groupBy`. Without
  `Grouped.with(...)`, the internal topic and downstream state store still have no key
  serde.
- **Writing `Long` counts directly with `Serdes.Long()`.** `Serdes.Long()` encodes an
  8-byte big-endian binary integer, not ASCII digits. Downstream consumers (and JSON
  tools) expecting human-readable numbers will see raw binary bytes unless you convert
  the count to text (`Long.toString(n)`) and serialize with `Serdes.String()`.
- **Masking the problem with a global default serde.** Setting `default.value.serde`
  to `StringSerde` hides missing serdes until a stage carries a `Long` or custom POJO,
  at which point the app crashes later with a `ClassCastException` on the first record.

## Try it

Run the starter first and read the startup exception in the output. Then pass the
appropriate `Grouped.with(...)` serdes to `groupBy`, and verify that counts are
written to `item-counts` as text strings.

### What to look for

Look for `state REBALANCING -> RUNNING` with no `stream thread died` line. Across the
24 seeded order lines, `widget` appears 24 times, `gadget` 12 times, and `gizmo` 6
times. You may see more than three records on `item-counts`: a `KTable` converted with
`.toStream()` emits a changelog of updates as running counts climb toward their final
values.

