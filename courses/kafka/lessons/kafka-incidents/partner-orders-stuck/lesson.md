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
        Partner orders' `paid` updates are still written by payments, and their
        `created` updates are now written by the new `partner-api`. Both use the order
        id as the key, but partner-api is a Java service (murmur2 hash) and payments uses
        librdkafka's default (CRC32). For most order ids the two hashes pick different
        partitions, and fulfilment never sees the pair together.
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
        A Kafka Streams join is done per partition: task N reads partition N of its
        inputs and keeps its own window store. Two records with the same key only meet
        if every producer put that key on the same partition number. With murmur2 and
        CRC32 on six partitions about one key in six still lines up by chance, so a few
        partner orders ship and most do not. On call: make the producers agree (set
        `partitioner: murmur2_random` on the librdkafka producers, or have one service
        write both updates), and re-key or replay the partner orders that missed the
        join.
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
        Healthy, every order ships and the ratio is about 1 (1.02 on this lab before the
        release). With partner-api released it fell to about 0.72 to 0.84, settling near
        the expected 0.79: a quarter of orders are partner orders, and about five in six
        of those no longer join. Reading `order-updates` for one partner order id
        shows the split, for example `created` on partition 2 and `paid` on partition 4:
        68 of the partner orders paid in the first three minutes were split like that,
        while all 1595 web orders had both updates on one partition.
---

**#fulfilment, 10:30**: *"Orders placed through partners are paid but never ship.
Web orders ship fine. It started after this morning's releases."*

Every order gets two updates on `order-updates`, both keyed by order id: `created`
when it is placed and `paid` once payments has charged it. fulfilment, a Kafka Streams
application, joins the two within two minutes and writes a shipment. This morning
partner-api went out, a Java service that now writes the `created` update for partner
orders. A Streams version bump also went out this week.

## How to investigate

- **What share stops shipping?** Compare the rate of records on `shipments` with the
  rate of orders checkout places, by source (`orders_events_total{service="checkout"}`
  has `orders_web` and `orders_partner`).
- **Who writes `order-updates` now?** `kafka-consumer-groups.sh --list` in the
  console shows the services that read `orders`.
- **Where do one order's updates land?** Read `order-updates` with
  `--property print.key=true` from a partition and offset, and look for a partner
  order's `created` and `paid`. Type `help` in the console for the read-only tools.

## Your job

1. Press **Start incident**. The platform runs normally for a few minutes; watch
   shipments against orders. The incident runs for 15 minutes.
2. Find **when** it started, **where** the cause is and **what** is happening.
3. Prove it with a MetricsQL query in **Explore**.
