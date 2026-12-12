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
        Only one partition of `orders` is behind. A bulk import of Acme's orders is
        keyed by the tenant id `acme`, so every one of its records lands on that one
        partition, and one payments member must charge them all, one after the other.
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
        A partition is consumed by one member of a group at a time, so its records are
        processed in order by one thread. Normal orders are keyed by order id and
        spread over all six partitions. The import keys by tenant, so its whole rate
        hits one partition, beyond what one consumer can charge, and its lag grows
        while the other five stay near zero. Adding members does not help: the busy
        partition still has one owner. On call: slow or pause the import, and key it by
        order id (ordering per order is all payments needs), or give that tenant's
        traffic its own topic with enough partitions.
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
        Partition 2 holds the key `acme`. On this lab, with the import at about 25
        records a second on top of normal traffic, its lag grew by about 2 records a
        second (36 after 30 seconds, 157 after 90, 302 after three minutes) while the
        other five partitions stayed between 0 and 9. The group's total was a few
        hundred, as the brief says, and nearly all of it was Acme's import.
---

**#support, 11:05**: *"Acme Corp's orders take minutes to show up as paid. Everyone
else is fine. Total lag on payments is only a few hundred."*

payments is three consumers sharing the six partitions of `orders`. Its lag alert
looks at the whole group, and the whole group is only a few hundred records behind,
which at four orders a second does not explain minutes of delay for one customer, and
no delay at all for the others.

## How to investigate

- **Where is the lag?** `kafka_group_lag{group="payments",topic="orders"}` has a
  `partition` label. So does `kafka_partition_high_watermark`, whose rate is how
  fast each partition receives records.
- **Who owns the busy partition?** In the console, `kafka-consumer-groups.sh
  --describe --group payments` lists each partition with its lag and its member.
- **What is on it?** Read a few records with their keys. Type `help` in the
  console for the read-only tools.

## Your job

1. Press **Start incident**. The platform runs normally for a few minutes; watch
   payments' lag per partition. The incident runs for 15 minutes.
2. Find **when** it started, **where** the cause is and **what** is happening.
3. Prove it with a MetricsQL query in **Explore**.
