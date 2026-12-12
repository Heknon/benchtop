---
title: The frozen dashboard
summary: Revenue on the dashboard stopped moving while orders keep coming in.
kind: incident
stage: capstone
minutes: 15
concepts: [hanging-transaction, read-committed, consumer-lag]
assumes: [A transaction that never ends]
sources:
  - target/kafka_2.13-4.3.2/bin/kafka-transactions.sh
  - target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/clients/producer/ProducerConfig.java#TRANSACTION_TIMEOUT_CONFIG
tools: [victoriametrics:explore]
console:
  examples:
  - kafka-consumer-groups.sh --describe --group dashboard
  - kafka-transactions.sh list
  - kafka-transactions.sh describe-producers --topic ledger-entries --partition 0
incident:
  duration_s: 900
  timeline:
    - at: 0
      load: 4
    - at: {min: 150, max: 420}
      fault: true
      set:
        ledger: {hang: true}
hints:
  - Start with the dashboard's consumer group. Is its lag growing on one partition or on all of them, and is the group still alive?
  - A consumer can only read up to some offset. Compare `kafka_partition_high_watermark` and `kafka_partition_last_stable_offset` for the topic the dashboard reads.
  - "In the console, `kafka-transactions.sh describe-producers --topic ledger-entries --partition 0` lists each producer writing to that partition, and whether it has a transaction open."
quiz:
  questions:
    - id: start
      kind: time
      prompt: When did the dashboard stop moving? (to the minute)
      tolerance_s: 60
      hint: Find where the dashboard group's lag leaves its usual band of a few records.
    - id: cause
      prompt: Where is the cause?
      options:
        - {id: ledger, label: "ledger, which writes `ledger-entries`"}
        - {id: dashboard, label: "dashboard, the consumer of `ledger-entries`"}
        - {id: sink, label: "warehouse-sink, deployed this morning"}
        - {id: payments, label: "payments, which writes the `paid` updates"}
      answer: ledger
      hint: The dashboard's consumer is connected and polling. Is there anything on the topic it is allowed to read?
      explanation: >-
        The dashboard is healthy: it has read everything it is allowed to read. A
        transaction opened by a ledger producer (a reconciliation run, `ledger-reconcile-*`)
        on every partition of `ledger-entries` never committed or aborted, and nothing
        behind it is visible to a read_committed consumer.
    - id: mechanism
      prompt: What is happening?
      options:
        - {id: lso, label: "An open transaction holds the last stable offset, and read_committed readers stop there"}
        - {id: evicted, label: "The dashboard's consumer exceeds max.poll.interval.ms and keeps rejoining"}
        - {id: aborted, label: "Ledger's transactions abort, so the dashboard skips every new entry"}
        - {id: offset, label: "The dashboard committed an offset past the end and waits for new data"}
      answer: lso
      hint: Compare the high watermark with the last stable offset on `ledger-entries`.
      explanation: >-
        A read_committed consumer may not read past the last stable offset: the first
        offset of the oldest transaction still open on the partition. Ledger's normal
        transactions keep committing behind the stalled one, so the high watermark
        grows while the last stable offset stays put, and the dashboard's lag grows
        with it. On call: find the open producer with `kafka-transactions.sh
        describe-producers` or `list`, and abort it (`kafka-transactions.sh abort`, or
        fix the process that holds it). Left alone, the broker aborts it only when its
        `transaction.timeout.ms` expires, here 15 minutes. `find-hanging` only lists
        transactions older than the maximum transaction timeout, so it stays empty
        until then.
    - id: evidence
      kind: query
      backend: victoriametrics
      language: metricsql
      prompt: Write a query that returns how many records on `ledger-entries` read_committed consumers cannot see yet.
      must_include: [ledger-entries, last_stable_offset]
      expect:
        value: {gt: 50}
      mistakes:
        - pattern: kafka_group_lag
          message: The dashboard's lag is the symptom. Show the records it is not allowed to read, from the topic's own offsets.
        - pattern: log_start_offset
          message: The log start offset moves with retention. Compare the end of the log with the offset read_committed readers stop at.
      hint: The exporter publishes both offsets per partition with `topic` and `partition` labels.
      placeholder: sum(kafka_partition_high_watermark{topic="ledger-entries"} - ...)
      explanation: >-
        The gap between the high watermark and the last stable offset is the part of
        the log that exists but is not committed yet. Normally it is near zero; here it
        grows with every ledger entry written behind the open transaction (about 330
        records in the first 75 seconds on this lab).
---

**#revenue, 14:20**: *"Revenue on the dashboard stopped moving about twenty minutes
ago. Orders are still coming in and checkout is green. Three deploys went out this
morning: dashboard, warehouse-sink, ledger."*

Finance watches the dashboard's revenue figure through the day, and it has not
changed since lunch. Checkout keeps placing orders, payments keeps charging them.
Somewhere between a charge and the dashboard, records stopped arriving, or stopped
being readable.

## How to investigate

- **Is the dashboard behind, or is nothing arriving?** Compare the dashboard
  group's lag (`kafka_group_lag{group="dashboard"}`) with the growth of the topic it
  reads, in **Explore** (MetricsQL).
- **What is the consumer allowed to read?** The exporter publishes three offsets per
  partition: log start, high watermark and last stable offset. Which of them is
  moving?
- **Who writes to that topic, and how?** The console has the read-only Kafka tools:
  `kafka-consumer-groups.sh --describe --group dashboard`, `kafka-transactions.sh
  list`, `kafka-transactions.sh describe-producers --topic <topic> --partition 0`.
  Type `help` for the list.

## Your job

1. Press **Start incident**. The platform runs normally for a few minutes; watch
   the dashboard's lag and spot when it starts to climb. The incident runs for 15
   minutes.
2. Find **when** it started, **where** the cause is and **what** is happening.
3. Prove it with a MetricsQL query in **Explore**.
