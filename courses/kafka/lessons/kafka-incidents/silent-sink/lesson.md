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
        The sink reads every record on `shipments`, so nothing is stuck. It was
        redeployed with `errors.tolerance=all` and no dead-letter topic, and a new express
        service started writing shipments to the same topic as plain JSON. Each of those
        fails in the converter and is skipped without a trace.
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
        The sink's `JsonConverter` has `schemas.enable=true`, so it expects every value
        to be `{"schema": ..., "payload": ...}`. fulfilment writes that envelope; the
        express service writes bare `{"order_id": ...}`, which the converter cannot
        turn into a Connect record. With `errors.tolerance=none` the task would fail
        and the connector would show it. With `all` the record is skipped, the offset is
        committed, and without `errors.deadletterqueue.topic.name` (and with
        `errors.log.enable` off) nothing records what was lost. On call: add a
        dead-letter topic with `errors.deadletterqueue.context.headers.enable=true`,
        replay the skipped range, and agree on one format for the topic.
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
        The express service writes one shipment a second, and every one of them is
        dropped, so the gap grows by about 60 a minute and settles near 300 over a
        5-minute window. On this lab it read 117 two minutes after the redeploy and
        236 four minutes after, while the sink's group lag stayed between 0 and 15 and
        the connector and its task reported RUNNING throughout. Healthy, the gap is
        within a few records of zero. The connector's config shows the other half:
        `errors.tolerance` is `all` and there is no `errors.deadletterqueue.topic.name`.
---

**#data, 16:10**: *"The warehouse database has fewer orders than the orders topic for
today. No errors anywhere, the connector is RUNNING."*

warehouse-sink is a Connect FileStreamSink that copies `shipments` into the warehouse
(a file stands in for the table). The connector and its task both report RUNNING, the
worker log at its default level is quiet, and the sink's consumer group is not behind.
Still, the counts do not match.

## How to investigate

- **How big is the gap, and since when?** `kafka_partition_high_watermark{topic="shipments"}`
  counts what arrives; `orders_warehouse_rows` counts the lines the sink wrote.
- **What is the sink configured to do?** `curl connect:8083/connectors/warehouse-sink/config`
  and `/status` in the console. Which `errors.*` settings are there, and which are
  missing?
- **What is on the topic?** Read a few records from `shipments`. Type `help` in the
  console for the read-only tools.

## Your job

1. Press **Start incident**. The platform runs normally for a few minutes; watch the
   topic and the warehouse. The incident runs for 15 minutes.
2. Find **when** it started, **where** the cause is and **what** is happening.
3. Prove it with a MetricsQL query in **Explore**.
