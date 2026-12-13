---
title: The warehouse is short
summary: The warehouse has fewer shipments than the topic, and the connector says RUNNING.
kind: incident
stage: capstone
minutes: 15
concepts: [connect-errors, converters]
assumes: [Bad records in a sink]
sources:
  - target/kafka-4.3.2-src/connect/runtime/src/main/java/org/apache/kafka/connect/runtime/ConnectorConfig.java#ERRORS_TOLERANCE_CONFIG
  - target/kafka-4.3.2-src/connect/runtime/src/main/java/org/apache/kafka/connect/runtime/SinkConnectorConfig.java#DLQ_TOPIC_NAME_CONFIG
tools: [victoriametrics:explore]
console:
  examples:
  - curl connect:8083/connectors/warehouse-sink/status
  - curl connect:8083/connectors/warehouse-sink/config
  - kafka-console-consumer.sh --topic shipments --max-messages 5
incident:
  duration_s: 900
  timeline:
    - at: 0
      load: 4
    - at: {min: 150, max: 420}
      fault: true
      set:
        warehouse-sink: {drop_plain_json: true}
hints:
  - "Compare what arrives on `shipments` with what the warehouse writes: `kafka_partition_high_watermark{topic=\"shipments\"}` against `orders_warehouse_rows`."
  - "The sink's consumer group is not behind, so the sink reads every record. Read the connector's config: what does it do with a record it cannot convert, and where does that record go?"
  - "Read a few records on `shipments`. Do they all have the `schema` and `payload` envelope that a JsonConverter with `schemas.enable=true` expects?"
quiz:
  questions:
    - id: start
      kind: time
      prompt: When did the warehouse start falling short? (to the minute)
      tolerance_s: 60
      hint: Find where the topic's growth and the warehouse's growth part ways.
    - id: cause
      prompt: Where is the cause?
      options:
        - {id: sink, label: "warehouse-sink: its error handling and the records it is sent"}
        - {id: fulfilment, label: "fulfilment, which writes fewer shipments than before"}
        - {id: worker, label: "the Connect worker, which restarts the sink's task in a loop"}
        - {id: file, label: "the warehouse file, which drops lines when it is busy"}
      answer: sink
      hint: The sink's group lag is near zero. It reads every record. What happens after the read?
      explanation: >-
        `fulfilment` is writing normally, the Connect worker is stable, and the sink's
        consumer group lag stays near zero—meaning `warehouse-sink` is reading and
        committing every offset on `shipments`. The loss happens inside
        `warehouse-sink` itself: it was redeployed with `errors.tolerance=all` and no
        dead-letter queue, while a new express service began publishing plain JSON
        records to `shipments` that fail the sink's value converter and get silently
        discarded.
    - id: mechanism
      prompt: What is happening?
      options:
        - {id: tolerated, label: "The converter rejects plain JSON records, and errors.tolerance=all drops them silently"}
        - {id: offsets, label: "The sink commits offsets before writing, and loses records on every restart"}
        - {id: filtered, label: "A transform in the sink filters out records from the express service"}
        - {id: retention, label: "Retention deletes records before the sink can read them"}
      answer: tolerated
      hint: Compare one express record with one fulfilment record on `shipments`.
      explanation: >-
        `warehouse-sink` uses `JsonConverter` with `schemas.enable=true`, which
        requires every value to carry the Connect `{"schema": ..., "payload": ...}`
        envelope. `fulfilment` writes that envelope, but the new express service
        writes bare JSON (`{"order_id": ...}`), causing deserialization to fail inside
        the converter. With `errors.tolerance=none` (the default), the task would
        immediately transition to `FAILED` and trigger an alert. Because
        `errors.tolerance=all` was set without `errors.deadletterqueue.topic.name` and
        with `errors.log.enable` off, Connect swallows each converter exception,
        commits the offset anyway, and leaves the connector reporting `RUNNING` with
        zero error logs. Immediate remediation: configure a dead-letter queue
        (`errors.deadletterqueue.topic.name` +
        `errors.deadletterqueue.context.headers.enable=true`) and enable error logging
        (`errors.log.enable=true`), fix the express producer (or the converter config)
        so all writers share one schema/envelope format, and reset the sink's offsets
        to replay the missed window. Long-term prevention: never deploy
        `errors.tolerance=all` without both a DLQ and an alert on DLQ write rate (or
        Connect's `total-record-errors` metric), and enforce topic schemas via Schema
        Registry.
    - id: evidence
      kind: query
      backend: victoriametrics
      language: metricsql
      prompt: Write a query that returns how many more records arrived on `shipments` than the warehouse wrote, over the last 5 minutes.
      must_include: [shipments, orders_warehouse_rows]
      expect:
        value: {gt: 100, lt: 450}
      mistakes:
        - pattern: kafka_group_lag
          message: The sink is not behind; it reads everything. Compare what the topic received with what the warehouse wrote.
      hint: "Subtract `increase(orders_warehouse_rows[5m])` from the increase of the high watermark on `shipments`, summed over partitions."
      placeholder: sum(increase(kafka_partition_high_watermark{topic="shipments"}[5m])) - ...
      explanation: >-
        `sum(increase(kafka_partition_high_watermark{topic="shipments"}[5m])) -
        increase(orders_warehouse_rows[5m])` compares records written to the topic
        against rows landed in the warehouse over the same 5-minute window. Healthy,
        this difference stays within a few records of zero. Once the express service
        starts publishing ~1 plain-JSON shipment per second, every one of them is
        dropped, pushing the 5-minute gap up by ~60/min toward ~300 (117 two minutes
        after the redeploy and 236 after four minutes on this lab), even while the
        sink's consumer lag stays between 0 and 15 and `/status` reports `RUNNING`.
        Checking `/config` supplies the rest of the proof: `errors.tolerance` is `all`
        with no `errors.deadletterqueue.topic.name`.
---

**#data, 16:10**: *"Analytics just ran the daily reconciliation and the warehouse
table is missing rows compared to today's `shipments` count. No errors in the logs,
no alerts fired, and the connector still says `RUNNING`."*

`warehouse-sink` is a Kafka Connect `FileStreamSink` that streams records from
`shipments` into the warehouse (represented here by an append-only file). The
connector and its task both report `RUNNING`, the worker logs at default level are
completely quiet, and the sink's consumer group is keeping up with the topic—yet the
row count keeps drifting further behind `shipments`.

## How to investigate

- **Quantify the gap and find when it started.** In **Explore**, compare incoming
  records on `shipments` (`kafka_partition_high_watermark{topic="shipments"}`)
  against rows written to the warehouse (`orders_warehouse_rows`) to see when the two
  curves diverge and how fast the shortfall grows.
- **Check consumer lag and connector status.** Verify the sink's consumer group lag
  (`kafka_group_lag`) in **Explore**, and run
  `curl connect:8083/connectors/warehouse-sink/status` in the console to distinguish
  a stalled or restarting task from one that is actively advancing offsets.
- **Inspect connector configuration and raw topic records.** Run
  `curl connect:8083/connectors/warehouse-sink/config` to review the sink's
  converters, transforms, and error-handling settings, then sample raw values on
  `shipments` with `kafka-console-consumer.sh --topic shipments --max-messages 5` to
  check whether every record matches what the sink expects. Type `help` in the
  console for all available read-only tools.

## Your job

1. Press **Start incident**. The platform runs normally for a few minutes before the
   fault triggers; watch `shipments` ingress against `orders_warehouse_rows`. The
   incident runs for 15 minutes.
2. Determine **when** the shortfall began, **where** the root cause lives, and
   **what** mechanism is causing rows to vanish without an error.
3. Prove your diagnosis with a MetricsQL query in **Explore**.
