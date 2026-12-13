---
title: Charged twice
summary: Some customers were charged twice while the payment provider was slow.
kind: incident
stage: capstone
minutes: 15
concepts: [poll-liveness, rebalancing, idempotent-consumer]
assumes: [Slower than max.poll.interval.ms]
sources:
  - target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/clients/consumer/ConsumerConfig.java#MAX_POLL_INTERVAL_MS_CONFIG
  - target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/clients/consumer/ConsumerRebalanceListener.java
tools: [victoriametrics:explore]
console:
  examples:
  - kafka-consumer-groups.sh --describe --group payments --members
  - kafka-consumer-groups.sh --describe --group payments --state
incident:
  duration_s: 900
  timeline:
    - at: 0
      load: 4
    - at: {min: 150, max: 420}
      fault: true
      set:
        payments: {provider_latency_ms: 2500}
hints:
  - Look at the payments consumer group over time, not at one moment. Does its set of members, or who owns which partition, stay the same?
  - "Work out how long one call to `consume()` takes to process: the batch size times the provider's latency. Compare that with the group's `max.poll.interval.ms`."
  - "`kafka_group_rebalances_total{group=\"payments\"}` counts every change of assignment the exporter saw. Look at how fast it rises."
quiz:
  questions:
    - id: start
      kind: time
      prompt: When did the duplicate charges start? (to the minute)
      tolerance_s: 60
      hint: Find where the provider's latency or the group's rebalances leave their usual level.
    - id: cause
      prompt: Where is the cause?
      options:
        - {id: payments, label: "payments: its processing time per poll against its config"}
        - {id: provider, label: "the payment provider, which retries the charge itself"}
        - {id: checkout, label: "checkout, which places some orders twice"}
        - {id: broker, label: "the brokers, which deliver some records twice"}
      answer: payments
      hint: Count the orders on `orders`. Are there more records than orders, or is the same record charged twice?
      explanation: >-
        Every order appears on `orders` exactly once, ruling out duplicate writes from
        checkout or broker redelivery. The payment provider also charges only once per
        API call—its latency spike was the trigger, not the bug. The duplicates come
        from `payments` itself: when downstream latency pushed batch processing past
        its poll-liveness budget, the consumer lost ownership of its partitions and
        replayed uncommitted records.
    - id: mechanism
      prompt: What is happening?
      options:
        - {id: evicted, label: "Members exceed max.poll.interval.ms, are evicted, and uncommitted batches are charged again"}
        - {id: retries, label: "The provider times out, and payments retries the same charge until it succeeds"}
        - {id: autocommit, label: "Auto-commit commits offsets before the charge, so a crash replays the batch"}
        - {id: dupes, label: "A producer retry writes the same order twice to the topic"}
      answer: evicted
      hint: One batch of 5 orders at 2.5 s per charge takes 12.5 s. How long may a member go between polls?
      explanation: >-
        `payments` fetches up to 5 records per `poll()`/`consume()` and commits offsets
        only after the whole batch finishes. When provider latency jumps to 2.5 s per
        call, processing one batch takes ~12.5 s, exceeding `max.poll.interval.ms`
        (10 s). Even though the background heartbeat thread stays alive, the broker
        evicts the slow member for failing to call `poll()` in time and triggers a
        rebalance. Another member takes over the partition from the last committed
        offset and charges every order that the evicted member had already processed
        in its unfinished batch; when the evicted member later tries to commit, the
        broker rejects it with a commit failure. Immediate remediation: lower
        `max.poll.records` (e.g., to 1-2) and/or raise `max.poll.interval.ms` well
        above worst-case batch duration (batch size x provider timeout), and cap
        provider HTTP timeouts so a single call cannot stall a batch indefinitely.
        Long-term prevention: make charges idempotent by passing an idempotency key
        derived from `order_id` to the payment provider (or checking a durable
        processed-orders table), because Kafka delivers at-least-once and any
        rebalance or crash can replay uncommitted records.
    - id: evidence
      kind: query
      backend: victoriametrics
      language: metricsql
      prompt: Write a query that shows how often the payments group changed its assignment in the last 5 minutes.
      must_include: [payments, rebalances]
      expect:
        value: {gt: 8}
      mistakes:
        - pattern: provider_latency
          message: The provider's latency is the trigger. Show what it does to the consumer group.
        - pattern: duplicate
          message: Duplicate charges are the symptom finance reported. Show the group behaviour that causes them.
      hint: The exporter publishes `kafka_group_rebalances_total` with a `group` label. It is a counter.
      placeholder: increase(kafka_group_rebalances_total{...}[5m])
      explanation: >-
        `increase(kafka_group_rebalances_total{group="payments"}[5m])` measures
        assignment churn over a rolling 5-minute window. On a healthy afternoon it
        stays at 0 to 2 (only moving on deploys). On this lab, once provider latency
        hit 2.5 s, rebalances jumped to 7 within the first minute and 16 after two,
        while `payments` recorded 56 duplicate charges and group lag climbed from a
        few records to roughly 450. In the console, running
        `kafka-consumer-groups.sh --describe --group payments --members` back-to-back
        corroborates the metric: member IDs rotate between runs and surviving members
        temporarily absorb all six partitions while evicted members rejoin.
---

**#payments, 15:40**: *"Finance just flagged duplicate charges on customer cards from
this afternoon—not every order, but enough to trigger refunds. The payment provider
already admitted their API was slow for a stretch."*

`payments` is a three-member consumer group reading the six partitions of `orders`.
Each member pulls up to 5 records per poll (`max.poll.interval.ms` is set to 10000),
calls the payment provider for each order, writes a `paid` event to `order-updates`,
and commits offsets at the end of the batch. Because the provider already copped to a
slow afternoon, the team's working theory is that the provider retried slow requests
internally—or that `checkout` double-submitted orders while waiting. Verify what
actually happened before closing the ticket on the vendor.

## How to investigate

- **Rule out upstream duplicates first.** Compare incoming order volume on `orders`
  against `payments` activity in **Explore** (`orders_events_total` and
  `kafka_partition_high_watermark{topic="orders"}`). If the same order appears twice
  on the topic, the fault is upstream of `payments`.
- **Correlate the provider timeline.** Plot `orders_provider_latency_ms` in
  **Explore** to see when latency shifted, how high it went, and whether the timing
  matches the incident window.
- **Check consumer group stability.** Graph `kafka_group_members{group="payments"}`,
  `kafka_group_rebalances_total{group="payments"}`, and
  `kafka_group_lag{group="payments"}`. A healthy group holds steady membership and
  zero rebalances; churning membership or rising rebalances points to consumer-side
  instability.
- **Inspect live membership in the console.** Run `kafka-consumer-groups.sh
  --describe --group payments --members` and `--state` several times a few seconds
  apart to see whether member IDs and partition assignments stay put or keep
  shifting. Type `help` in the console for all available read-only tools.

## Your job

1. Press **Start incident**. The platform runs normally for a few minutes before the
   fault triggers; keep an eye on the `payments` group and provider metrics. The
   incident runs for 15 minutes.
2. Determine **when** it started, **where** the root cause lives, and **what**
   mechanism produced the duplicate charges.
3. Prove your diagnosis with a MetricsQL query in **Explore**.
