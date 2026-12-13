---
title: Partner orders never ship
summary: Orders placed through partners are paid but never ship; web orders ship fine.
kind: incident
stage: capstone
minutes: 15
concepts: [keys-partitioning, partition-ordering, streams-joins]
assumes: [Two clients, two partitions]
sources:
  - docs/evidence/partitioner_mismatch.py
  - target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/common/utils/Utils.java#murmur2
tools: [victoriametrics:explore]
console:
  examples:
  - kafka-consumer-groups.sh --list
  - kafka-console-consumer.sh --topic order-updates --partition 0 --offset 0 --max-messages 10 --property print.key=true
incident:
  duration_s: 900
  timeline:
    - at: 0
      load: 4
    - at: {min: 150, max: 420}
      fault: true
      set:
        partner-api: {release: true}
hints:
  - "Compare how fast shipments are written with how fast orders are placed. What share of orders stops shipping, and what share of orders comes from partners?"
  - "fulfilment joins each order's `created` and `paid` updates on `order-updates`. A Streams join only sees records of the same key on the same partition number. Who writes each of the two updates for a partner order now?"
  - "The Java client hashes keys with murmur2; librdkafka's default partitioner uses CRC32. Same key, two hashes, often two partitions."
quiz:
  questions:
    - id: start
      kind: time
      prompt: When did partner orders stop shipping? (to the minute)
      tolerance_s: 60
      hint: Find where the rate of shipments drops below the rate of orders, or when a new consumer group appears on `orders`.
    - id: cause
      prompt: Where is the cause?
      options:
        - {id: partitioners, label: "the producers of `order-updates`, which partition the same key differently"}
        - {id: streams, label: "fulfilment, whose join broke with the Streams version bump"}
        - {id: payments, label: "payments, which stopped writing `paid` for partner orders"}
        - {id: window, label: "fulfilment's join window, too short for partner orders"}
      answer: partitioners
      hint: Both updates of a partner order are on `order-updates`. Are they on the same partition?
      explanation: >-
        Both `created` and `paid` events are present on `order-updates` for every
        partner order, ruling out missing writes from `payments`, a broken Streams
        upgrade, or an expired join window. The culprit is a partitioner mismatch
        between the two producers writing `order-updates`: the new Java `partner-api`
        service hashes the `order_id` key with Kafka's Java default (`murmur2`), while
        `payments` (built on `librdkafka`) uses `librdkafka`'s default (`CRC32`). For
        most partner order IDs, the two hash functions choose different partitions.
    - id: mechanism
      prompt: What is happening?
      options:
        - {id: copartition, label: "The join only matches records on the same partition, and the two updates land on different ones"}
        - {id: order, label: "The `paid` update arrives before `created`, and the join drops records out of order"}
        - {id: schema, label: "partner-api writes `created` in a format fulfilment cannot parse"}
        - {id: lag, label: "fulfilment is too far behind on partner orders to join them in time"}
      answer: copartition
      hint: Find one partner order id on `order-updates` and note the partition of each of its updates.
      explanation: >-
        Kafka Streams executes stream-stream joins locally per partition: task N reads
        partition N and keeps its own isolated window state store. Two records with
        the same key can only join if every producer maps that key to the exact same
        partition number (co-partitioning). Because `murmur2` and `CRC32` agree by
        chance on only ~1 in 6 keys across six partitions, roughly five-sixths of
        partner orders split their `created` and `paid` events onto different
        partitions and silently expire out of `fulfilment`'s join window without ever
        producing a shipment. Immediate remediation: align the partitioner across all
        producers—configure `partitioner=murmur2_random` on the `librdkafka` producers
        (or route `created` writes back through a single producer/service)—and replay
        or re-key the partner orders that missed the join. Long-term prevention:
        standardize on `murmur2_random` in shared client configs across languages,
        document partitioner requirements for any multi-producer keyed topic, and
        alert on the end-to-end `shipments / orders` conversion ratio.
    - id: evidence
      kind: query
      backend: victoriametrics
      language: metricsql
      prompt: Write a query that returns shipments written per order placed, over the last 5 minutes.
      must_include: [shipments, orders_events_total]
      expect:
        value: {gt: 0.5, lt: 0.9}
      mistakes:
        - pattern: kafka_group_lag
          message: No consumer is behind. Compare what goes in (orders placed) with what comes out (shipments written).
        - pattern: orders_import
          message: The bulk import is not running. Count checkout's web and partner orders.
      hint: "Divide the rate of `kafka_partition_high_watermark{topic=\"shipments\"}` (summed over partitions) by the rate of checkout's `orders_web` and `orders_partner` events."
      placeholder: sum(rate(kafka_partition_high_watermark{topic="shipments"}[5m])) / sum(rate(...))
      explanation: >-
        `sum(rate(kafka_partition_high_watermark{topic="shipments"}[5m])) /
        sum(rate(orders_events_total{service="checkout",event=~"orders_web|orders_partner"}[5m]))`
        tracks end-to-end order-to-shipment conversion. Healthy, every order ships and
        the ratio sits right around 1.0 (1.02 on this lab before the release). After
        `partner-api` rolls out, the ratio drops into the 0.72 to 0.84 band, settling
        near the theoretical 0.79: partner orders make up 25% of volume, and 5/6 of
        them (~21% of all orders) fail to join. Inspecting `order-updates` confirms it
        directly: partner order IDs show `created` on one partition (e.g., partition 2)
        and `paid` on another (e.g., partition 4)—68 partner orders split in the first
        three minutes, while all 1,595 web orders kept both updates on the same
        partition.
---

**#fulfilment, 10:30**: *"Partner orders are getting charged, but almost none of them
are generating shipments. Web orders are shipping normally. This started right after
this morning's releases."*

Every order produces two updates on `order-updates`, both keyed by `order_id`: a
`created` event when placed and a `paid` event after `payments` charges it.
`fulfilment`—a Kafka Streams application—joins the two events within a two-minute
window and emits a record to `shipments`. Two changes shipped recently: this morning,
`partner-api` (a new Java service) took over writing `created` updates for partner
orders, and earlier this week `fulfilment` received a Kafka Streams version bump.

## How to investigate

- **Measure the end-to-end drop-off.** In **Explore**, compare the rate of records
  written to `shipments` (`kafka_partition_high_watermark{topic="shipments"}`) against
  checkout's incoming web and partner order rates
  (`orders_events_total{service="checkout"}` with `orders_web` and `orders_partner`).
  Check when the ratio shifts and what fraction of orders stopped shipping.
- **Check consumer health and active services.** Verify `kafka_group_lag` for
  `payments` and `fulfilment` in **Explore**, and run
  `kafka-consumer-groups.sh --list` in the console to confirm which services are
  actively consuming `orders` and `order-updates` without falling behind.
- **Trace a partner order on `order-updates`.** Sample messages with keys using
  `kafka-console-consumer.sh --topic order-updates --partition <N> --offset <O>
  --max-messages 10 --property print.key=true`. Look for a single partner `order_id`:
  verify whether both `created` and `paid` exist, whether their payloads look valid,
  and which partition each event landed on. Type `help` in the console for all
  available read-only tools.

## Your job

1. Press **Start incident**. The platform runs normally for a few minutes before the
   release triggers; watch `shipments` throughput against incoming orders. The
   incident runs for 15 minutes.
2. Determine **when** it started, **where** the root cause lives, and **what**
   mechanism is preventing partner orders from shipping.
3. Prove your diagnosis with a MetricsQL query in **Explore**.
