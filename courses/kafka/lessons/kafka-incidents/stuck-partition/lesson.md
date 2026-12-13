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
        All three `payments` members are alive and assigned, and the same member's
        other partition is processing orders with zero lag—ruling out a crashed
        consumer, a broker outage, or a payment-provider issue. The stall is caused by
        a single poison-pill record on one partition of `orders`, written by another
        producer that registered an incompatible schema under `orders-import-value`
        (bypassing the compatibility checks on `orders-value`). Every subsequent
        order on that partition is blocked behind that one offset.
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
        The offending record's writer schema (under `orders-import-value`) declares
        `amount_cents` as a `string`, whereas `payments` deserializes with the
        `orders-value` reader schema where `amount_cents` is an `int`. Avro schema
        resolution cannot coerce a `string` into an `int`, so deserialization fails on
        every attempt. Because `payments` handles errors by seeking back to the failed
        offset and retrying without committing, that partition's committed offset
        freezes while lag grows by ~1/6 of incoming traffic (the other five partitions
        keep draining normally). Immediate remediation: unblock the partition by
        skipping the poison offset (`kafka-consumer-groups.sh --reset-offsets` to
        offset + 1 after archiving the raw record, or routing deserialization failures
        to a dead-letter topic) and stop the offending producer from publishing under
        the wrong subject. Long-term prevention: wrap consumer deserialization so
        permanent schema/format errors go straight to a dead-letter queue instead of
        infinite retries, enforce `TopicNameStrategy` (`<topic>-value`) with
        `BACKWARD`/`FULL` compatibility in Schema Registry, and reject unregistered or
        cross-subject schema IDs in CI or broker-side validation.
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
        `kafka_group_lag{group="payments",topic="orders"}` (or `max by
        (partition)(...)`) immediately separates the one stuck partition from the five
        healthy ones. On this lab, the stuck partition's lag climbs at ~0.7 records/s
        (17 after 30 s, 57 after 90 s) while the other five hover between 0 and 2, and
        `payments` logs 51 deserialization errors in 90 seconds—one per retry loop.
        (Which partition stalls depends on the bad record's key.) Reading the exact
        record at the frozen committed offset reveals the wire header `00 00 00 00 3e`:
        magic byte `0x00` followed by schema ID 62, registered under
        `orders-import-value` instead of `orders-value`.
---

**#payments, 13:50**: *"Payments have been delayed for a chunk of orders since
lunchtime—feels like a third of traffic—and the `payments` lag alert is firing."*

`payments` is a three-member consumer group reading the six partitions of `orders`
(two partitions per member). The alert only tracks total group lag, so on the surface
it looks like one of the three instances crashed, froze, or hit a bad host. Check the
signals before restarting pods.

## How to investigate

- **Localize the lag by partition.** In **Explore**, break
  `kafka_group_lag{group="payments",topic="orders"}` and
  `kafka_group_committed_offset{group="payments",topic="orders"}` down by `partition`.
  If a member were down or slow, both of its partitions would lag; if only a single
  partition's committed offset stops advancing, the problem is narrower.
- **Check member liveness and service telemetry.** Run
  `kafka-consumer-groups.sh --describe --group payments --members` (and `--describe
  --group payments`) in the console to confirm all three members are alive and
  assigned. In **Explore**, check `orders_events_total{service="payments"}` and
  `orders_provider_latency_ms` for error counters or downstream slowdowns.
- **Inspect the next unread record if an offset is stuck.** Read that single offset
  with `kafka-console-consumer.sh --topic orders --partition <N> --offset <M>
  --max-messages 1`. For Schema Registry-framed payloads, byte 0 is `0x00` and bytes
  1-4 are the big-endian schema ID, which you can inspect with
  `curl registry:8081/schemas/ids/<id>` and `curl registry:8081/subjects`. Type `help`
  in the console for all available read-only tools.

## Your job

1. Press **Start incident**. The platform runs normally for a few minutes before the
   fault triggers; watch `payments` lag and committed offsets per partition. The
   incident runs for 15 minutes.
2. Determine **when** it started, **where** the root cause lives, and **what**
   mechanism halted progress.
3. Prove your diagnosis with a MetricsQL query in **Explore**.
