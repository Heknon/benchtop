---
title: Your first connector
summary: Copy a legacy system's export file into a topic with a FileStreamSource connector, configured as JSON.
kind: config
stage: happy
minutes: 8
concepts: [connect-basics]
assumes: [Your first records]
sources:
  - target/kafka-4.3.2-src/connect/runtime/src/main/java/org/apache/kafka/connect/runtime/ConnectorConfig.java
  - target/kafka_2.13-4.3.2/bin/connect-distributed.sh
kafka:
  connector: legacy-import
  check_wait_s: 15
  topics:
    - {name: legacy-orders, partitions: 1}
  files:
    legacy-orders.txt: |
      {"seq":0,"order_id":"o-8001","amount_cents":11111}
      {"seq":1,"order_id":"o-8002","amount_cents":5443}
      {"seq":2,"order_id":"o-8003","amount_cents":13437}
      {"seq":3,"order_id":"o-8004","amount_cents":21829}
      {"seq":4,"order_id":"o-8005","amount_cents":2082}
      {"seq":5,"order_id":"o-8006","amount_cents":2873}
      {"seq":6,"order_id":"o-8007","amount_cents":18059}
      {"seq":7,"order_id":"o-8008","amount_cents":3584}
      {"seq":8,"order_id":"o-8009","amount_cents":12482}
      {"seq":9,"order_id":"o-8010","amount_cents":19596}
      {"seq":10,"order_id":"o-8011","amount_cents":2400}
      {"seq":11,"order_id":"o-8012","amount_cents":17127}
runtime:
  timeout: 30
hints:
  - Read the worker's answer in the run's output. Which setting does it say is missing?
  - "`FileStreamSourceConnector` takes a `file` to read and a `topic` to write. The worker's own defaults decide everything else, converters included."
  - Compare one record in the run's panel with the matching line of `legacy-orders.txt`. Is it the same text?
checks:
  - id: running
    type: connector
    title: "`legacy-import` and its task are RUNNING"
    state: RUNNING
    wait_s: 10
    pass: "`legacy-import` and its 1 task are RUNNING."
  - id: copied
    type: records
    title: "`legacy-orders` holds the file's twelve lines"
    topic: legacy-orders
    count: 12
    pass: "`legacy-orders` holds the file's 12 lines."
  - id: verbatim
    type: records
    title: Each record is the line as the file has it
    topic: legacy-orders
    fields: {order_id: "~^o-\\d+$"}
    fail: "The records on `legacy-orders` are not the file's lines as written: the value is not the line's JSON object."
    pass: Each of the 12 values is the line itself.
  - id: inorder
    type: records
    title: The lines are in file order
    topic: legacy-orders
    ordered_by: seq
    pass: The 12 lines are in the order of the file.
---

The warehouse team wants the nightly export file from a legacy order system
streamed into a Kafka topic. The first instinct is a 30-line Python script that
tails the file and calls `produce()`. Then production reality arrives: the
script needs to remember its byte offset across restarts so it does not
re-import old lines, retry cleanly when a broker restarts, scale out, and
expose health checks. Every team moving data into or out of Kafka ends up
rebuilding that exact plumbing.

**Kafka Connect** is that plumbing, built as a reusable runtime. A Connect
**worker** is a long-running JVM service (`bin/connect-distributed.sh` starts
one) that hosts **connectors** — plugins that copy data between Kafka and
external systems:

- A **source connector** reads from an external system (a file, a database, an
  S3 bucket) and produces records to Kafka topics.
- A **sink connector** consumes records from Kafka topics and writes them to an
  external system.

Inside a worker, each connector splits its work into one or more **tasks**,
which are the actual threads moving records. For source connectors, the worker
persists source offsets (here, the byte position in the file) in an internal
Kafka topic (`_connect-offsets`), so a restart picks up right where it left
off:

```text
  legacy-orders.txt
         |
  [ worker: legacy-import (task 0) ] ---> legacy-orders
         |
  offsets saved in _connect-offsets
```

## Configuring a connector as JSON

You do not write or deploy application code to run a connector. Instead, you
submit a JSON configuration to the worker's REST API
(`PUT /connectors/<name>/config`). The worker validates the settings, launches
the tasks, and exposes their live health at `/connectors/<name>/status`:

```json
{
  "connector.class": "org.apache.kafka.connect.file.FileStreamSourceConnector",
  "tasks.max": "1",
  "file": "legacy-orders.txt",
  "topic": "legacy-orders"
}
```

Every connector shares core settings like `connector.class` (which plugin to
run) and `tasks.max` (the upper limit on parallel tasks). Plugin-specific
settings — `file` and `topic` here — tell `FileStreamSourceConnector` what to
read and where to write.

## Why converters matter even on day one

A source connector produces Connect's internal `SourceRecord` objects (a value
plus an optional schema). Before anything hits Kafka, a **converter** turns
each key and value into wire bytes.

If your connector config omits converter settings, the worker's defaults take
over. Like Kafka's shipped `connect-distributed.properties`, this lab's worker
defaults to `JsonConverter` with schemas enabled — which wraps every plain text
line inside a bulky `{"schema": ..., "payload": ...}` JSON envelope. To write
each line of the file verbatim as raw text bytes, override the converters on
the connector:

```json
"key.converter": "org.apache.kafka.connect.storage.StringConverter",
"value.converter": "org.apache.kafka.connect.storage.StringConverter"
```

> [!NOTE]
> In this lab, the runner submits your JSON to the Connect worker for you,
> automatically scoping the connector name, topic name, file path, and
> credentials to your run.

## Common traps

- **Omitting required plugin settings such as `topic`**: the worker rejects the
  config at submission time and tells you which property is missing.
- **Relying on the worker's default converters**: `JsonConverter` wraps each
  line in a Connect schema envelope and escapes the JSON line as a string
  inside `"payload"`, breaking consumers that expect the raw line.
- **Expecting `tasks.max > 1` to parallelize a single file**:
  `FileStreamSourceConnector` always runs a single task because one file cannot
  be meaningfully split across tasks; `legacy-orders` also has one partition to
  preserve strict file order.

## Try it

`starter.json` sets only `connector.class` and `tasks.max`. Complete the
connector configuration so `legacy-import` reads `legacy-orders.txt` and writes
each line verbatim to `legacy-orders`.

### What to look for

The `legacy-import` connector and its task both reach `RUNNING`, and
`legacy-orders` holds all 12 lines in file order, each value matching the exact
JSON object from the file with no extra wrapper.
