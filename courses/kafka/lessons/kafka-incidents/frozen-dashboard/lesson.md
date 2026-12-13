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
        `dashboard` itself is healthy, connected, and actively polling—it has simply
        consumed everything it is allowed to see. `payments` is still charging orders
        and `warehouse-sink` is unrelated. The fault is in `ledger`: a reconciliation
        producer (`ledger-reconcile-*`) opened a transaction across the partitions of
        `ledger-entries` and stalled without committing or aborting, blocking all
        `read_committed` consumers behind it.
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
        A `read_committed` consumer can never read past the partition's Last Stable
        Offset (LSO)—the first offset belonging to the oldest open transaction on that
        partition. Even though `ledger`'s normal producers continue committing fresh
        transactions right behind the stalled reconciliation run, the broker cannot
        advance the LSO until the oldest open transaction resolves. As a result, the
        high watermark climbs steadily while the LSO stays frozen, and `dashboard`'s
        lag grows in lockstep. Immediate remediation: locate the stalled producer with
        `kafka-transactions.sh list` or `kafka-transactions.sh describe-producers
        --topic ledger-entries --partition 0`, then abort the hanging transaction with
        `kafka-transactions.sh abort` (or restart/fix the stuck reconciliation job).
        Left alone, the broker only aborts it once `transaction.timeout.ms` expires
        (15 minutes here); note that `kafka-transactions.sh find-hanging` stays empty
        until a transaction exceeds the broker's maximum timeout. Long-term prevention:
        keep `transaction.timeout.ms` tight (seconds, not 15 minutes) for interactive
        topics, enforce bounded timeouts on batch/reconciliation jobs, and alert on
        sustained `high_watermark - last_stable_offset` gaps.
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
        `sum(kafka_partition_high_watermark{topic="ledger-entries"} -
        kafka_partition_last_stable_offset{topic="ledger-entries"})` measures the exact
        number of replicated records hidden behind an uncommitted boundary. Under
        normal operation this gap hovers near zero because transactions commit quickly.
        Once the reconciliation producer stalls, the gap grows with every new ledger
        entry written behind it (reaching roughly 330 records in the first 75 seconds
        on this lab), proving the blockage is at the topic's transactional boundary
        rather than in `dashboard`'s consumer code.
---

**#revenue, 14:20**: *"Live revenue on the finance dashboard flatlined about twenty
minutes ago. Checkout is green and orders are still flowing, so something downstream
is stuck. Three deploys went out this morning: `dashboard`, `warehouse-sink`, and
`ledger`."*

Finance watches the dashboard's live revenue total throughout the day, and the number
has not budged since lunch. Upstream looks healthy: `checkout` is placing orders and
`payments` is charging them. Somewhere between a completed charge and the dashboard's
readout, new ledger entries stopped being written, stopped being consumed, or stopped
being visible.

## How to investigate

- **Check whether the consumer is behind or starved.** In **Explore**, compare
  `kafka_group_lag{group="dashboard"}` against the write rate of `ledger-entries`
  (`kafka_partition_high_watermark{topic="ledger-entries"}`). If lag is flat and the
  topic stopped growing, look upstream; if both are climbing, `dashboard` is not
  advancing.
- **Verify consumer group health.** In the console, run
  `kafka-consumer-groups.sh --describe --group dashboard` to confirm whether
  `dashboard` has active members, whether lag is on one partition or all of them, and
  where its current offset sits relative to the log end.
- **Compare the topic's partition offset boundaries.** The exporter exposes three
  offsets per partition: `kafka_partition_log_start_offset` (retention floor),
  `kafka_partition_high_watermark` (latest replicated write), and
  `kafka_partition_last_stable_offset` (visibility limit for `read_committed`
  consumers). Comparing how each moves tells you whether records are arriving and
  whether consumers are permitted to read them.
- **Inspect active producers and transactions.** Use `kafka-transactions.sh list` and
  `kafka-transactions.sh describe-producers --topic <topic> --partition 0` in the
  console to see what producers are writing to a topic and their current state. Type
  `help` in the console for all available read-only tools.

## Your job

1. Press **Start incident**. The platform runs normally for a few minutes before the
   fault triggers; watch `dashboard`'s lag and `ledger-entries` offsets. The incident
   runs for 15 minutes.
2. Determine **when** it started, **where** the root cause lives, and **what**
   mechanism froze the dashboard.
3. Prove your diagnosis with a MetricsQL query in **Explore**.
