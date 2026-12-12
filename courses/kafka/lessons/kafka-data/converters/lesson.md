---
title: Converters and schemas.enable
summary: A sink fails on the first record an application wrote as plain JSON. Make it read them.
kind: config
stage: failure
minutes: 8
concepts: [converters]
assumes: [Your first connector]
sources:
  - target/kafka_2.13-4.3.2/config/connect-distributed.properties#value.converter.schemas.enable
kafka:
  connector: to-warehouse
  topics:
    - name: shipments
      partitions: 1
      seed: {count: 12, key: "o-{9001 + i}", value: '{{"order_id": "o-{9001 + i}", "carrier": "dhl", "weight_g": {500 + 37 * i}}}'}
runtime:
  timeout: 30
hints:
  - Read the task's error in the run's output or the first check. What does the converter expect each value to contain?
  - Look at one record on `shipments`. Does it have that shape?
  - Converter settings can be given per connector, prefixed with the converter they belong to.
checks:
  - id: running
    type: connector
    title: "`to-warehouse` and its task are RUNNING"
    state: RUNNING
    wait_s: 15
    pass: "`to-warehouse` and its 1 task are RUNNING."
  - id: written
    type: file
    title: All twelve shipments reached the warehouse file
    file: warehouse.txt
    lines: 12
    contains: [o-9001, o-9012]
    wait_s: 20
    pass: "`warehouse.txt` has all 12 shipments."
---

The shipping service writes `shipments` as plain JSON, one object per record. The
warehouse team adds a sink connector to copy the topic into their store, and the task
fails on the first record:

```text
org.apache.kafka.connect.errors.DataException: JsonConverter with schemas.enable
requires "schema" and "payload" fields and may not contain additional fields.
```

A sink connector never sees bytes. The worker consumes each record and hands the key
and value to a **converter**, which turns bytes into Connect's internal form, a
value plus an optional schema, before the connector writes it. `JsonConverter` can
read JSON in two shapes, and `schemas.enable` picks which:

```text
 schemas.enable=true (the shipped default):
   {"schema": {"type": "struct", "fields": [...]},
    "payload": {"order_id": "o-9001", "carrier": "dhl", ...}}

 schemas.enable=false:
   {"order_id": "o-9001", "carrier": "dhl", ...}
```

With `true`, every record must be that envelope, so that sinks which need types (a
JDBC table, say) know them. Applications almost never write it; it is what Connect
writes when a source connector uses `JsonConverter` with the default. The worker
config Kafka ships, `config/connect-distributed.properties`, sets
`value.converter.schemas.enable=true`, and this lab's worker keeps that default.

Converter settings belong to the connector that needs them. A connector config may
name its own converters and pass them settings, prefixed with `key.converter.` or
`value.converter.`:

```json
"value.converter": "org.apache.kafka.connect.json.JsonConverter",
"value.converter.schemas.enable": "false"
```

`StringConverter` is the other way out when the sink only needs the text: it hands
the connector the bytes as a string, whatever they contain.

## Common traps

- `"schemas.enable": "false"` without the prefix. The worker passes it to no
  converter, and the task fails exactly as before.
- Fixing it in the worker's config. Every connector on that worker changes, and
  the next one that writes the envelope breaks instead.
- `JsonConverter` on keys that are plain text such as `o-9001`. They are not JSON
  at all; keep keys on `StringConverter`.

## Try it

The starter sinks `shipments` into `warehouse.txt` with `JsonConverter` and the
worker's default for `schemas.enable`. Change the connector's config so the task reads
the shipping service's records.

### What to look for

The task RUNNING instead of FAILED, and twelve lines in the warehouse file, one per
shipment.
