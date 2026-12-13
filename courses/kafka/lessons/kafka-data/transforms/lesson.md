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

The legacy order system dumps cancelled order IDs into `cancelled.txt`, one ID
per line (`o-8003`, `o-8011`, ...). Downstream services reading `cancellations`
need two things that `FileStreamSourceConnector` does not produce on its own:

1. Each record **keyed** by its `order_id` as plain text, so cancellations hash
   to the same partition as other events for that order.
2. A `"source": "legacy-export"` field stamped onto every value so consumers
   know which system originated the cancellation.

Out of the box, `FileStreamSourceConnector` emits records with a `null` key and
a bare string value (`"o-8003"`). Writing and operating a separate
consumer-producer microservice just to add one field and set a key is overkill.

## Single message transforms (SMTs)

For lightweight, stateless, per-record reshaping, Kafka Connect provides
**single message transforms** (SMTs). SMTs run in-process inside the connector
task as an ordered pipeline — after a source connector produces a record and
before the converter serializes it (or, for a sink, after the converter
deserializes it and before the sink writes it):

```text
  file line -> [Source Task] -> [SMT 1] -> [SMT 2] -> ...
                                                       |
                             cancellations <- [Conv] <-+
```

You declare the chain with `transforms` (a comma-separated list of names you
choose) and configure each step under `transforms.<name>.*`:

```json
"transforms": "wrap,stamp",
"transforms.wrap.type": "org.apache.kafka.connect.transforms.HoistField$Value",
"transforms.wrap.field": "order_id",
"transforms.stamp.type": "org.apache.kafka.connect.transforms.InsertField$Value",
"transforms.stamp.static.field": "source",
"transforms.stamp.static.value": "legacy-export"
```

Most built-in transforms ship in `$Key` and `$Value` variants so you can target
whichever side of the record you want to reshape. Four transforms from Kafka's
`org.apache.kafka.connect.transforms` package cover the common reshaping steps:

- **`HoistField$Value` / `$Key`**: wraps a bare value into a struct under one
  field name (`"o-8003"` becomes `{"order_id": "o-8003"}`).
- **`InsertField$Value` / `$Key`**: adds a field — either a fixed
  `static.field` / `static.value`, or record metadata like topic, partition,
  offset, or timestamp.
- **`ValueToKey`**: copies one or more `fields` from the value into a new
  struct on the key (`key` becomes `Struct{order_id=o-8003}`).
- **`ExtractField$Key` / `$Value`**: unwraps a single `field` out of a struct
  so the key or value becomes that bare scalar (`"o-8003"`).

Notice how `ValueToKey` and `ExtractField$Key` work as a pair: `ValueToKey`
always builds a struct on the key, and `ExtractField$Key` pulls the raw string
out of that struct so `StringConverter` writes `o-8003` instead of a struct
representation.

> [!NOTE]
> Keep SMTs strictly for small, stateless, single-record adjustments (renaming,
> masking, routing, keying, stamping metadata). Anything needing lookups,
> joins, aggregations, or fan-out belongs in a real stream processor where it
> can be unit-tested, versioned, and scaled independently.

## Common traps

- **Stopping after `ValueToKey` without extracting the field**: `ValueToKey`
  sets the key to a Connect `Struct`. `StringConverter` then serializes it as
  `Struct{order_id=o-8003}` instead of `o-8003`, which breaks key matching and
  partition hashing against other topics.
- **Listing transforms in the wrong order**: transforms execute strictly in the
  order listed in `"transforms"`. Running `ValueToKey` before `HoistField`
  fails because `order_id` does not exist on the value yet.
- **Stuffing business logic into long SMT chains**: a ten-step JSON transform
  chain is effectively an untestable program hidden inside deployment config.

## Try it

`starter.json` already uses `HoistField$Value` (`wrap`) to turn each file line
into `{"order_id": "o-80xx"}`. Extend the `transforms` chain so every record on
`cancellations` is keyed by its plain-text `order_id` and also carries
`"source": "legacy-export"` in its value.

### What to look for

`cancellations-import` and its task are `RUNNING`, and `cancellations` holds 8
records whose keys are plain `o-80xx` strings and whose JSON values contain
both `order_id` and `"source": "legacy-export"`.
