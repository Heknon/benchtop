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
      seed: {file: _shipments.jsonl}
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

The shipping service publishes plain JSON objects to `shipments`. The warehouse
team configures a `FileStreamSinkConnector` with `JsonConverter` to write those
shipments to `warehouse.txt`, starts it, and the task immediately crashes on
the very first record:

```text
org.apache.kafka.connect.errors.DataException: JsonConverter with schemas.enable
requires "schema" and "payload" fields and may not contain additional fields.
```

Nothing is wrong with the shipping service's JSON. The mismatch is inside the
Connect pipeline.

## Where converters sit in a sink pipeline

A sink connector never reads raw bytes from Kafka. The Connect worker consumes
each record and runs its **key converter** and **value converter** first,
turning raw bytes into Connect's internal data model (a value plus an optional
schema) before handing the record to the sink task:

```text
  shipments (bytes) -> [Converter] -> Connect Record -> [Sink]
```

`JsonConverter` supports two completely different JSON wire formats, controlled
by `schemas.enable`:

```text
  schemas.enable=true (Connect worker default):
    {"schema": {"type": "struct", "fields": [...]},
     "payload": {"order_id": "o-9001", "carrier": "dhl"}}

  schemas.enable=false (schemaless plain JSON):
    {"order_id": "o-9001", "carrier": "dhl"}
```

When `schemas.enable=true`, `JsonConverter` expects every JSON message to be a
two-field envelope containing `"schema"` and `"payload"` — the format another
Connect source connector writes by default so typed sinks (like a JDBC
connector) know column types. Regular application producers almost never emit
that envelope; they write plain JSON objects. Because Kafka's default
`connect-distributed.properties` sets `value.converter.schemas.enable=true`,
any sink using `JsonConverter` on application-produced JSON fails unless you
override it.

## Scoping converter settings per connector

Rather than changing the shared worker defaults, configure each converter
directly inside the connector JSON using the `key.converter.` or
`value.converter.` prefix:

```json
"value.converter": "org.apache.kafka.connect.json.JsonConverter",
"value.converter.schemas.enable": "false"
```

Here, `value.converter` selects `JsonConverter` for the value side, and
`value.converter.schemas.enable` passes `schemas.enable=false` specifically to
that value converter. If a sink only needs the raw text without parsing JSON at
all, `StringConverter` is an even simpler alternative — it passes the UTF-8
bytes straight through as a string.

> [!TIP]
> Always keep `key.converter` and `value.converter` independent. Topics whose
> values are JSON objects almost always have plain-text keys like `o-9001` —
> which are not valid JSON and should stay on `StringConverter`.

## Common traps

- **Writing `"schemas.enable": "false"` without the `value.converter.`
  prefix**: Connect only forwards prefixed keys to the converter, so an
  unprefixed setting is silently ignored and the task keeps crashing.
- **Changing `value.converter.schemas.enable` in the worker config**: a worker
  is shared by many connectors; flipping the worker default fixes this sink
  while breaking other connectors that rely on schema envelopes.
- **Using `JsonConverter` for plain-text keys**: a bare key like `o-9001` is
  not valid JSON (it has no quotes), so `JsonConverter` fails to parse it. Keep
  plain-text ID keys on `StringConverter`.

## Try it

`starter.json` sinks `shipments` into `warehouse.txt` using `JsonConverter`
with the worker's default `schemas.enable=true`. Update the connector config so
the task decodes the shipping service's plain JSON records cleanly.

### What to look for

`to-warehouse` and its task stay `RUNNING` instead of `FAILED`, and
`warehouse.txt` receives all 12 shipment lines (`o-9001` through `o-9012`).
