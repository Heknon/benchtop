---
title: Bad records in a sink
summary: Keep a sink running past records it cannot convert, without losing them.
kind: config
stage: failure
minutes: 8
concepts: [connect-errors]
assumes: [Converters and schemas.enable]
sources:
  - target/kafka-4.3.2-src/connect/runtime/src/main/java/org/apache/kafka/connect/runtime/ConnectorConfig.java#ERRORS_TOLERANCE_CONFIG
  - target/kafka-4.3.2-src/connect/runtime/src/main/java/org/apache/kafka/connect/runtime/SinkConnectorConfig.java#DLQ_TOPIC_NAME_CONFIG
kafka:
  connector: to-warehouse
  check_wait_s: 15
  topics:
    - {name: shipments, partitions: 1, seed: {file: _shipments.jsonl}}
    - {name: shipments-dlq, partitions: 1}
runtime:
  timeout: 30
hints:
  - Read the task's error. Which record stopped it, and what is in it?
  - "`ConnectorConfig.java` and `SinkConnectorConfig.java` define the `errors.*` settings with their documentation. Which decides whether a failed record stops the task, and which decides where it goes?"
  - Someone has to find out why a record ended up aside. What would they need to know about it besides its bytes?
checks:
  - id: running
    type: connector
    title: "`to-warehouse` and its task keep RUNNING"
    state: RUNNING
    wait_s: 10
    pass: "`to-warehouse` and its 1 task are RUNNING."
  - id: good
    type: file
    title: The twelve good shipments reached the warehouse
    file: warehouse.txt
    lines: 12
    contains: [o-9101, o-9115]
    wait_s: 20
    pass: "`warehouse.txt` has the 12 good shipments."
  - id: parked
    type: records
    title: The three unreadable records are on `shipments-dlq`
    topic: shipments-dlq
    count: 3
    keys: 3
    pass: "`shipments-dlq` holds the 3 unreadable records."
  - id: context
    type: records
    title: Each parked record says why it failed
    topic: shipments-dlq
    headers: [__connect.errors.exception.class.name, __connect.errors.offset]
    pass: Each parked record carries the error's class and its original offset in headers.
---

The warehouse sink has run for weeks. One morning a service starts writing a few
`shipments` records as plain text instead of JSON, and the sink's task stops on the
first of them. Nothing reaches the warehouse until someone restarts the task, and it
stops again on the same record, because its offset was never committed.

That is Connect's default, `errors.tolerance=none`: any error converting or
transforming a record fails the task. It is the safe default, since nothing is lost
silently, and the wrong one for a sink that must keep up while a few records are bad.

`errors.tolerance=all` makes the task skip records that fail in conversion or in a
transform and carry on. On its own that means skipping: the record is gone from the
sink's point of view, and the task, its status and its logs at the default level all
look healthy. Two more settings decide what happens to a skipped record:

```json
"errors.tolerance": "all",
"errors.deadletterqueue.topic.name": "shipments-dlq",
"errors.deadletterqueue.context.headers.enable": "true",
"errors.log.enable": "true"
```

A **dead letter queue** (DLQ) is a topic the sink writes failed records to, with
their original key and value bytes. It exists for sink connectors only. With
`context.headers.enable`, each DLQ record carries headers under `__connect.errors.`:
the original topic, partition and offset, the connector and task, the stage that
failed (`VALUE_CONVERTER` here) and the exception's class and message. That is what
someone needs a week later to find out what went wrong and replay the records once it
is fixed. `errors.log.enable` also logs each failure in the worker's log.

```text
 shipments --> converter --ok--> FileStreamSink --> warehouse.txt
                   |
                   +--fails--> shipments-dlq  (+ __connect.errors.* headers)
```

Tolerance covers the converter and transforms. An exception inside the connector's
own `put()`, a database rejecting a row, still fails the task.

## Common traps

- `errors.tolerance=all` without a DLQ. Bad records vanish, the connector is
  RUNNING, and the only trace is a skipped-record metric nobody watches.
- A DLQ without context headers. You have the bytes, but not where they came from
  or why they failed.
- A DLQ nobody reads. Alert on its growth, or it becomes a slower way to lose data.

## Try it

`shipments` holds fifteen records, three of them plain text. The starter's sink fails
on the first bad one. Make it write the twelve good shipments to the warehouse and
park the three bad ones on `shipments-dlq`, with headers that say what went wrong.

### What to look for

The task RUNNING, twelve lines in the warehouse file, and three records on the DLQ
whose headers name the failing stage and the original offsets.
