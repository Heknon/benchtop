---
title: Single message transforms
summary: Key the legacy system's cancellations by order id and stamp where they came from, in the connector config.
kind: config
stage: options
minutes: 7
concepts: [smts]
assumes: [Your first connector]
sources:
  - target/kafka-4.3.2-src/connect/transforms/src/main/java/org/apache/kafka/connect/transforms/InsertField.java
  - target/kafka-4.3.2-src/connect/transforms/src/main/java/org/apache/kafka/connect/transforms/ValueToKey.java
kafka:
  connector: cancellations-import
  check_wait_s: 15
  topics:
    - {name: cancellations, partitions: 3}
  files:
    cancelled.txt: |
      o-8003
      o-8011
      o-8017
      o-8024
      o-8030
      o-8042
      o-8045
      o-8051
runtime:
  timeout: 30
hints:
  - Look at the records the starter produces in the run's panel. What is their key, and what is in their value?
  - "`ValueToKey` builds the key from fields of the value; the result is a struct, not the bare id. Another transform takes one field out of a struct."
  - Transforms run in the order `transforms` lists them. Which ones need a field that an earlier one creates?
checks:
  - id: running
    type: connector
    title: "`cancellations-import` and its task are RUNNING"
    state: RUNNING
    wait_s: 10
    pass: "`cancellations-import` and its 1 task are RUNNING."
  - id: copied
    type: records
    title: "`cancellations` holds the eight cancellations"
    topic: cancellations
    count: 8
    fields: {order_id: "~^o-\\d+$"}
    pass: "`cancellations` holds the 8 cancellations, each with its `order_id`."
  - id: keyed
    type: records
    title: Each record is keyed by its order id, as plain text
    topic: cancellations
    keyed: true
    fields: {key: "~^o-\\d+$"}
    one_partition_per_key: true
    pass: All 8 records are keyed by their order id.
  - id: stamped
    type: records
    title: Each record says it came from the legacy export
    topic: cancellations
    fields: {source: legacy-export}
    pass: "All 8 records carry `source: legacy-export`."
---

The legacy order system exports cancelled order ids, one per line. Services that
react to cancellations need each record keyed by the order id, so that a cancellation
lands on the same partition as the rest of that order's events, and they want to know
where it came from. A source connector reading the file produces records with no key
and a bare string as the value.

You could put a small consumer-producer between the connector and the topic that
everyone reads. For per-record changes this small, Connect has **single message
transforms** (SMTs): functions applied to each record inside the connector's task,
after a source connector produces it and before the converter serializes it (for a
sink, after the converter and before the connector writes).

```text
 file line --> source task --> SMT 1 --> SMT 2 --> ...
                                                     |
                               topic <-- converter <-+
```

They are configured as a chain. `transforms` names the steps in order, and each step
takes `transforms.<name>.type` plus its own settings:

```json
"transforms": "wrap,stamp",
"transforms.wrap.type": "org.apache.kafka.connect.transforms.HoistField$Value",
"transforms.wrap.field": "order_id",
"transforms.stamp.type": "org.apache.kafka.connect.transforms.InsertField$Value",
"transforms.stamp.static.field": "source",
"transforms.stamp.static.value": "legacy-export"
```

Most transforms come in a `$Key` and a `$Value` variant, for the side they change.
The ones that matter here, all in Kafka's `connect-transforms`:

- `HoistField` wraps the whole key or value in a struct with one named field, so
  `"o-8003"` becomes `{"order_id": "o-8003"}`.
- `InsertField` adds a field: a fixed `static.field` and `static.value`, or the
  record's topic, partition, offset or timestamp.
- `ValueToKey` replaces the key with a struct built from the listed `fields` of the
  value.
- `ExtractField` replaces a struct with the value of one of its fields.

SMTs are for small, stateless, per-record changes: renaming, routing, adding a field,
picking the key. Anything that looks up other data, joins, aggregates or produces
several records from one belongs in a stream processor, where it can be tested and
scaled on its own.

## Common traps

- Stopping at `ValueToKey`. The key is then a struct, which `StringConverter` writes
  as `Struct{order_id=o-8003}` and nobody else keys by.
- Ordering the chain wrongly. A transform that needs `order_id` in the value fails
  if it runs before the one that creates it.
- Business logic in SMTs. A chain of ten transforms is a program without tests,
  versioning or a place to debug it.

## Try it

The starter wraps each line in `{"order_id": ...}`. Extend the chain so every record
is keyed by its order id as plain text and carries `"source": "legacy-export"`.

### What to look for

Eight records whose keys read `o-80xx` and whose values have both `order_id` and
`source`.
