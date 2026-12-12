---
title: The partition that stopped
summary: Payments are late for some orders, and the lag alert fires for the whole group.
kind: incident
stage: capstone
minutes: 15
concepts: [poison-pill, schema-evolution, consumer-lag]
assumes: [A record that cannot be read]
sources:
  - target/confluent_kafka-2.16.2/src/confluent_kafka/deserializing_consumer.py
  - target/confluent_kafka-2.16.2/src/confluent_kafka/schema_registry/avro.py
tools: [victoriametrics:explore]
console:
  examples:
  - kafka-consumer-groups.sh --describe --group payments
  - kafka-console-consumer.sh --topic orders --partition 0 --offset 0 --max-messages 1
  - curl registry:8081/subjects
incident:
  duration_s: 900
  timeline:
    - at: 0
      load: 4
    - at: {min: 150, max: 420}
      fault: true
      set:
        checkout: {bad_schema_record: true}
hints:
  - Break the payments lag down by partition. Is one partition behind, or all of them a little?
  - "On the stuck partition, `kafka_group_committed_offset` stops moving. That offset is the next record payments wants to read."
  - "Read that one record in the console: `kafka-console-consumer.sh --topic orders --partition N --offset M --max-messages 1`. Bytes 1 to 4 of a registry-framed value are the schema id."
quiz:
  questions:
    - id: start
      kind: time
      prompt: When did the partition stop? (to the minute)
      tolerance_s: 60
      hint: Find where one partition's committed offset stops moving.
    - id: cause
      prompt: Where is the cause?
      options:
        - {id: record, label: "one record on one partition of `orders`, written by another producer"}
        - {id: member, label: "the payments member that owns the partition, which has crashed"}
        - {id: provider, label: "the payment provider, which rejects some tenants' charges"}
        - {id: broker, label: "the broker that leads the partition, which stopped serving reads"}
      answer: record
      hint: The member is in the group and polling. What does it read, again and again?
      explanation: >-
        The payments member that owns the partition is alive and keeps reading the same
        record. A producer deploy registered its own schema under `orders-import-value`,
        a subject the compatibility rule for `orders-value` never checks, and sent one
        order with it. Every other record on the partition waits behind that one.
    - id: mechanism
      prompt: What is happening?
      options:
        - {id: poison, label: "payments cannot deserialize one record and seeks back to it forever"}
        - {id: lagging, label: "payments is slow on one partition because its records are larger"}
        - {id: evicted, label: "The member exceeds max.poll.interval.ms and the partition keeps moving"}
        - {id: compacted, label: "Compaction removed the next offset and the consumer waits for it"}
      answer: poison
      hint: Compare the record's schema with the one payments reads with. What type does `amount_cents` have in each?
      explanation: >-
        The record's schema declares `amount_cents` as a string; payments reads with
        the registered `orders-value` schema, where it is an int. Avro cannot resolve a
        string into an int, so the deserializer raises on that record. payments was
        written to retry: it seeks back to the same offset and tries again a second
        later, without committing. The partition's lag grows by about a sixth of the
        traffic while the five others are fine. On call: skip the record (commit its
        offset plus one, or park it on a dead-letter topic), then stop the producer from
        bypassing the subject the consumers rely on.
    - id: evidence
      kind: query
      backend: victoriametrics
      language: metricsql
      prompt: Write a query that returns the payments group's lag on `orders` per partition.
      must_include: [kafka_group_lag, payments]
      expect:
        value: {gt: 30}
      mistakes:
        - pattern: "^\\s*sum\\s*\\(\\s*kafka_group_lag"
          message: The group's total is what the alert shows. Keep the `partition` label so the stuck partition stands out.
        - pattern: provider_latency
          message: The provider is not involved. Look at where the group's lag is.
      hint: Keep the `partition` label, for example `max by (partition)(...)` or no aggregation at all.
      placeholder: kafka_group_lag{...}
      explanation: >-
        On this lab the stuck partition's lag grew by about 0.7 records a second (17
        after 30 seconds, 57 after 90) while the others stayed between 0 and 2, and
        payments counted 51 deserialization errors in 90 seconds, one per retry of
        each member's poll. The partition depends on the record's key, so it changes
        from one run to the next. Reading the record at the committed offset shows
        the frame `00 00 00 00 3e`: schema id 62, registered under
        `orders-import-value`, not under `orders-value`.
---

**#payments, 13:50**: *"Payments are delayed for about a third of orders since
lunchtime. The lag alert for payments is firing."*

payments is a consumer group of three members on the six partitions of `orders`. The
lag alert sums the lag of the whole group. Three members, a third of the orders: it
looks like one member is down or slow.

## How to investigate

- **Where is the lag?** `kafka_group_lag{group="payments",topic="orders"}` and
  `kafka_group_committed_offset` have a `partition` label. Which partition stopped,
  and at what offset?
- **Is the member alive?** `kafka-consumer-groups.sh --describe --group payments
  --members` in the console. `orders_events_total{service="payments"}` counts what
  payments does, including errors.
- **What is at that offset?** Read the one record. A registry-framed value starts
  with a zero byte and a four-byte schema id; the registry's
  `/schemas/ids/<id>` and `/subjects` say what it is. Type `help` in the console
  for the read-only tools.

## Your job

1. Press **Start incident**. The platform runs normally for a few minutes; watch
   payments' lag per partition. The incident runs for 15 minutes.
2. Find **when** it started, **where** the cause is and **what** is happening.
3. Prove it with a MetricsQL query in **Explore**.
