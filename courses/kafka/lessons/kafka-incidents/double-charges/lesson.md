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
        Every order is on `orders` once. The provider charges once per call. It is the
        payments consumer that calls it twice for the same record: the slow provider is
        the trigger, but the duplicates come from how payments polls and commits.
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
        payments takes up to 5 records per `consume()` and commits after the batch.
        With the provider at 2.5 s per call one batch takes about 12.5 s, longer than the
        group's `max.poll.interval.ms` of 10 s. The consumer leaves the group, its
        partitions move to another member, and that member starts from the last
        committed offset: the orders already charged in the unfinished batch are charged
        again. The commit of the evicted member then fails. On call: lower the batch,
        raise `max.poll.interval.ms` above the worst batch time, and make the charge
        idempotent (an idempotency key per order id at the provider, or a processed-ids
        check), because any rebalance can replay uncommitted records.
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
        `increase(kafka_group_rebalances_total{group="payments"}[5m])` is 0 to 2 on a
        healthy afternoon. On this lab, with the provider at 2.5 s, it reached 7 within
        the first minute and 16 after two, while payments counted 56 duplicate charges
        and the group's lag grew from a few records to about 450. The member ids in
        `kafka-consumer-groups.sh --describe --group payments --members` change from
        one run to the next, and one member at a time holds all six partitions.
---

**#payments, 15:40**: *"Some customers were charged twice this afternoon. Not many,
but finance noticed. The payment provider says their API was slow for a while."*

payments is a consumer group of three members on `orders`. For each order it calls
the payment provider, writes a `paid` update and commits. The provider has already
admitted to a slow afternoon, and a provider that retries a slow request on its side
would explain the duplicates nicely. Check before you accept that.

## How to investigate

- **What did the provider do?** `orders_provider_latency_ms` is the provider's
  latency as payments sees it. When did it change?
- **What did the group do?** `kafka_group_members{group="payments"}` and
  `kafka_group_rebalances_total{group="payments"}` show who is in the group and
  how often the assignment changes. In the console, run `kafka-consumer-groups.sh
  --describe --group payments --members` a few times and compare the member ids.
- **How long may one poll take?** payments takes up to 5 records per poll and
  commits after the batch; its `max.poll.interval.ms` is 10000. Type `help` in the
  console for the read-only tools.

## Your job

1. Press **Start incident**. The platform runs normally for a few minutes; watch the
   payments group. The incident runs for 15 minutes.
2. Find **when** it started, **where** the cause is and **what** is happening.
3. Prove it with a MetricsQL query in **Explore**.
