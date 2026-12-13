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
  - Look at Kafka Connect's `errors.*` settings: one controls whether a failed record stops the task, and another routes failed records to a dead letter queue topic.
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

The warehouse sink has copied `shipments` into `warehouse.txt` for weeks. One
morning, an upstream producer accidentally writes three plain-text strings
instead of JSON. On the first malformed record, the sink task crashes into
`FAILED`. Every valid shipment behind it stalls in Kafka. Even if an operator
restarts the task, it re-reads the exact same uncommitted offset and crashes
again — a classic **poison pill**.

This happens because Kafka Connect defaults to `errors.tolerance=none`: any
exception during conversion or an SMT immediately fails the task. That default
is deliberately conservative — it guarantees nothing is silently dropped — but
it means a single bad message halts the entire pipeline.

## Tolerating bad records without losing them

Setting `errors.tolerance=all` tells the worker to catch converter and
transform failures and keep processing subsequent records. On its own, however,
`errors.tolerance=all` simply discards the bad record while reporting the task
as `RUNNING`. To keep the pipeline moving *and* preserve every bad record for
investigation and replay, pair it with a **dead letter queue** (DLQ) and
diagnostic headers:

```json
"errors.tolerance": "all",
"errors.deadletterqueue.topic.name": "shipments-dlq",
"errors.deadletterqueue.context.headers.enable": "true",
"errors.log.enable": "true"
```

Here is how each record flows through the sink worker with those settings:

```text
  shipments -> [Converter] --ok--> [Sink] -> warehouse.txt
                    |
                 (fails)
                    |
                    +----> shipments-dlq
                           (+ __connect.errors.* headers)
```

Walk through what each setting adds:

1. **`errors.tolerance=all`**: prevents converter or SMT errors from killing
   the task.
2. **`errors.deadletterqueue.topic.name`**: writes the failed record's original
   key and value bytes untouched to the specified DLQ topic (available on sink
   connectors only).
3. **`errors.deadletterqueue.context.headers.enable=true`**: attaches
   `__connect.errors.*` headers to every DLQ record — including the original
   topic, partition, offset, connector/task name, failing stage (here
   `VALUE_CONVERTER`), and exception class and message — so an engineer can
   diagnose and replay it later.
4. **`errors.log.enable=true`**: also logs each error in the Connect worker
   logs for immediate visibility.

> [!WARNING]
> `errors.tolerance` and the DLQ only cover **converters and SMTs**. If the
> sink connector's own `put()` method throws an error (for example, a database
> constraint violation or a down target), the task still fails.

## Common traps

- **Setting `errors.tolerance=all` without a DLQ**: bad records disappear
  silently while the connector reports `RUNNING`, leaving only a skipped-record
  metric that is easy to miss.
- **Enabling a DLQ without `context.headers.enable=true`**: you save the raw
  bytes, but lose the original offset, failing stage, and exception details
  needed to debug why they failed.
- **Creating a DLQ that nobody monitors**: an unmonitored DLQ turns a loud
  failure into a silent backlog. Always alert on DLQ message growth.

## Try it

`shipments` contains 15 records: 12 valid JSON shipments and 3 plain-text
records. `starter.json` fails on the first bad record because
`errors.tolerance` is `"none"`. Update the connector config so the 12 good
shipments reach `warehouse.txt` and the 3 unreadable records land on
`shipments-dlq` with diagnostic context headers attached.

### What to look for

`to-warehouse` and its task stay `RUNNING`, `warehouse.txt` has 12 lines, and
`shipments-dlq` holds 3 records carrying `__connect.errors.exception.class.name`
and `__connect.errors.offset` headers.
