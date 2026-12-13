---
title: One customer is always late
summary: One tenant's orders take minutes to be paid while everyone else is fine.
kind: incident
stage: capstone
minutes: 15
concepts: [hot-partitions, consumer-lag, keys-partitioning]
assumes: [Finding a hot partition]
sources:
  - target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/clients/producer/internals/BuiltInPartitioner.java
  - target/kafka_2.13-4.3.2/bin/kafka-consumer-groups.sh
tools: [victoriametrics:explore]
console:
  examples:
  - kafka-consumer-groups.sh --describe --group payments
  - kafka-console-consumer.sh --topic orders --partition 0 --max-messages 5 --property print.key=true
incident:
  duration_s: 900
  timeline:
    - at: 0
      load: 4
    - at: {min: 150, max: 420}
      fault: true
      set:
        checkout: {bulk_import: {seconds: 900, rate: 25}}
hints:
  - The total lag hides where it is. Break `kafka_group_lag{group="payments"}` down by partition.
  - "Compare how fast each partition of `orders` grows: `rate(kafka_partition_high_watermark{topic=\"orders\"}[1m])` by partition."
  - "Records with the same key always go to the same partition. In the console, `kafka-console-consumer.sh --topic orders --partition N --max-messages 5 --property print.key=true` shows what is on the busy one."
quiz:
  questions:
    - id: start
      kind: time
      prompt: When did Acme's orders start falling behind? (to the minute)
      tolerance_s: 60
      hint: Find where one partition's lag leaves the usual band of a record or two.
    - id: cause
      prompt: Where is the cause?
      options:
        - {id: partition, label: "one partition of `orders`, which holds tenant acme's key"}
        - {id: member, label: "one payments member, whose host is slower than the others"}
        - {id: provider, label: "the payment provider, which throttles Acme's charges"}
        - {id: group, label: "the payments group, which needs more members overall"}
      answer: partition
      hint: Is the lag spread over the partitions, or on one? Who owns that partition?
      explanation: >-
        Lag is concentrated entirely on a single partition of `orders`, while the other
        five partitions—including the second partition owned by the same `payments`
        member—stay near zero. That rules out a slow host, provider throttling, or a
        group-wide capacity shortage. A bulk import is writing Acme's orders with the
        tenant ID `acme` as the record key, hashing all of them onto that one
        partition.
    - id: mechanism
      prompt: What is happening?
      options:
        - {id: hotkey, label: "A bulk import keyed by tenant sends all its records to one partition"}
        - {id: sticky, label: "The sticky partitioner sends whole batches to one partition at a time"}
        - {id: rebalance, label: "The group rebalances and leaves one partition without an owner"}
        - {id: retention, label: "Retention deleted Acme's records before payments could read them"}
      answer: hotkey
      hint: Look at the keys of the records on the busy partition.
      explanation: >-
        In Kafka, every record with the same key hashes to the same partition, and a
        partition is owned by at most one member of a consumer group at a time. Normal
        checkout traffic keys records by `order_id`, spreading load evenly across all
        six partitions. The bulk import keys by tenant (`acme`), funneling its entire
        25 records/s burst into a single partition and a single consumer thread—faster
        than one member can charge—while the other five partitions remain nearly idle.
        Scaling out `payments` by adding more members cannot fix a hot key because that
        partition still has only one owner. Immediate remediation: throttle or pause
        the bulk import so the hot partition can drain. Long-term prevention: key bulk
        imports by `order_id` (payments only needs per-order ordering, not per-tenant
        ordering), isolate bulk/backfill workloads on a dedicated topic with its own
        consumer pool, and alert on `max by (partition)(kafka_group_lag)` rather than
        relying only on group-total lag.
    - id: evidence
      kind: query
      backend: victoriametrics
      language: metricsql
      prompt: Write a query that returns the payments group's lag on `orders` for each partition.
      must_include: [kafka_group_lag, payments]
      expect:
        top: {partition: "2"}
        value: {gt: 100}
      mistakes:
        - pattern: "^\\s*sum\\s*\\(\\s*kafka_group_lag"
          message: The sum is the figure in the brief. Keep the `partition` label so you can see where the lag is.
        - pattern: orders_events_total
          message: The import counter shows that an import runs, not where its records wait. Use the group's lag.
      hint: Keep the `partition` label, for example with `sum by (partition)(...)` or no aggregation at all.
      placeholder: kafka_group_lag{...}
      explanation: >-
        `kafka_group_lag{group="payments",topic="orders"}` (or `sum by
        (partition)(...)`) exposes the skew immediately. Partition 2 holds the key
        `acme`: with the import adding ~25 records/s on top of normal traffic,
        partition 2's lag climbs by roughly 2 records/s (36 after 30 s, 157 after
        90 s, 302 after three minutes on this lab) while the other five partitions stay
        between 0 and 9. Summing across the group hid a severe single-customer delay
        inside a modest total of a few hundred records.
---

**#support, 11:05**: *"Acme Corp is reporting that their orders take minutes to show
up as paid. Every other customer's orders are clearing in under a second, and the
total lag on `payments` is only a few hundred records."*

`payments` runs three consumer instances across the six partitions of `orders`. The
group's lag alert only watches the sum across all partitions, and a few hundred
records of total lag would normally clear in seconds at baseline traffic—yet one
customer is seeing minutes of delay while everyone else is unaffected.

## How to investigate

- **Break lag down by partition.** In **Explore**, query
  `kafka_group_lag{group="payments",topic="orders"}` without summing away the
  `partition` label. Check whether lag is spread evenly, clustered on one member's
  partitions, or isolated to a single partition.
- **Compare ingress rate and downstream latency.** Plot
  `rate(kafka_partition_high_watermark{topic="orders"}[1m])` per partition alongside
  `orders_provider_latency_ms` to tell a write-rate imbalance apart from a slow
  payment provider.
- **Map partitions to consumer members.** In the console, run
  `kafka-consumer-groups.sh --describe --group payments` to see which member owns
  each partition. If a single host were slow, both of its assigned partitions would
  behave similarly.
- **Inspect the records and keys.** Sample messages from any lagging partition with
  `kafka-console-consumer.sh --topic orders --partition <N> --max-messages 5
  --property print.key=true` to see what traffic is landing there. Type `help` in the
  console for all available read-only tools.

## Your job

1. Press **Start incident**. The platform runs normally for a few minutes before the
   fault triggers; watch `payments` lag per partition. The incident runs for 15
   minutes.
2. Determine **when** it started, **where** the root cause lives, and **what**
   mechanism is delaying only one customer's orders.
3. Prove your diagnosis with a MetricsQL query in **Explore**.
