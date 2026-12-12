---
title: Adding partitions moves keys
summary: Grow a keyed topic from 3 to 6 partitions and measure how many keys land somewhere new.
kind: experiment
stage: failure
minutes: 8
concepts: [partition-count, keys-partitioning]
assumes: [Keys choose partitions]
sources:
  - docs/evidence/client_failure_modes.py
  - target/kafka_2.13-4.3.2/bin/kafka-topics.sh
tools: [victoriametrics:explore]
experiment:
  hypothesis: Growing a keyed topic from 3 to 6 partitions leaves almost every key (90% or more) on the partition it used before.
  steady_state:
    backend: victoriametrics
    query: 'max(orders_trial{trial="adding-partitions",metric="keys_moved_percent"})'
    label: keys that moved (%)
    threshold: 10
  baseline_s: 30
  inject: {lab: {trial: adding-partitions, keys: 200, before: 3, after: 6, hold_s: 20}}
  duration_s: 60
  recovery_s: 20
quiz:
  questions:
    - id: moved
      kind: value
      prompt: What share of the 200 keys went to a different partition after the topic grew to 6?
      window: [70, 90]
      unit: "%"
      options:
        - {id: few, label: "Under 10%", max: 10}
        - {id: some, label: "10% to 40%", min: 10, max: 40}
        - {id: half, label: "40% to 70%", min: 40, max: 70}
        - {id: most, label: "70% or more", min: 70}
      hint: Read the line after it steps up, late in the fault window.
      explanation: >-
        A key keeps its partition only when hash mod 6 equals hash mod 3, which holds for
        hash values whose remainder mod 6 is 0, 1 or 2: about half of them. The rest move
        to one of the new partitions 3, 4 or 5. The exact share depends on the keys; with
        these 200 keys it is the same on every run, because the hash is deterministic.
    - id: outcome
      kind: outcome
      prompt: Did the hypothesis hold?
      options:
        - {id: held, label: Held}
        - {id: rejected, label: Rejected}
        - {id: aborted, label: Aborted}
      explanation: >-
        The steady state allowed at most 10% of keys to move. Partition choice is a
        function of the partition count, so any change to the count moves keys, and
        doubling it moves a large share.
    - id: consequence
      prompt: |
        Before the change, a consumer kept a running total per customer in memory, for the
        partitions it owned. What happens to the totals right after the topic grows?
      options:
        - {id: split, label: "A moved customer's new events go to a member without its total"}
        - {id: copied, label: "Kafka moves each customer's old records to its new partition"}
        - {id: paused, label: "Producers wait until consumers have rebuilt their state"}
        - {id: fine, label: "Nothing: a rebalance hands each customer's total over"}
      answer: split
      hint: Old records stay where they were written. Where do a moved customer's new records go, and who reads them?
      explanation: >-
        Existing records never move. A moved customer now has history on its old partition
        and new events on another, possibly read by a different member, which starts from
        an empty total. Per-key state and per-key ordering both break across the change.
    - id: instead
      prompt: Your keyed topic needs more consumer parallelism than its 6 partitions allow. What keeps per-key order intact?
      options:
        - {id: newtopic, label: "Create a larger topic and cut producers and consumers over to it"}
        - {id: grow-fast, label: "Add partitions at night, when fewer records are in flight"}
        - {id: more-members, label: "Add consumers beyond 6; the extra ones share partitions"}
        - {id: unkeyed, label: "Drop the keys so records spread evenly over the partitions"}
      answer: newtopic
      hint: Which of these changes the key-to-partition mapping while keyed data already exists?
      explanation: >-
        A new topic with the larger count gives every key one partition from the start; a
        controlled cut-over (drain the old topic, then switch) keeps order. Growing at night
        still remaps keys, members beyond the partition count sit idle, and dropping keys
        gives up per-key order altogether. Sizing the count up front avoids the choice.
---

The `customer-events` topic was created with 3 partitions, and consumers keep
per-customer state. Traffic grows, the group needs more members, and a group
can use at most one member per partition. Someone runs:

```text
kafka-topics.sh --bootstrap-server ... --alter --topic customer-events --partitions 6
```

The command succeeds in a second. Kafka allows adding partitions to a topic
(never removing them), and existing records stay exactly where they are. What
changes is where **new** records go.

The producer chooses a partition from the key and the current partition count:

```text
partition = hash(key) mod partition_count
```

The Java client uses murmur2 for `hash`, librdkafka a CRC32-based hash by
default; either way the result depends on the count. After the producer
refreshes its metadata and sees 6 partitions, it computes `hash mod 6` where it
used to compute `hash mod 3`.

## What this experiment does

The `lab` service runs a trial on its own topic:

```text
 0s        30s                                 90s      110s
 |-baseline-|- 200 keys, 3 partitions          |-recovery-|
            |  wait 20 s, grow to 6,           |
            |  the same 200 keys again         |
```

1. It writes one record for each of 200 keys (`customer-0` to `customer-199`)
   to a topic with 3 partitions and notes each key's partition from the
   delivery report.
2. After 20 s it grows the topic to 6 partitions and writes the same 200 keys
   again with a fresh producer.
3. It publishes the share of keys whose partition changed as
   `orders_trial{trial="adding-partitions",metric="keys_moved_percent"}`.

The steady state is that share. The hypothesis holds if it stays at 10% or
below for the whole fault window.

Before you start, decide which keys can keep their partition. For a key to stay,
`hash mod 6` must equal `hash mod 3`. Pick a few numbers for `hash` and try it.

## Try it

Press **Start experiment**, wait for the line to change during the fault window,
then answer the questions. In Explore, `orders_trial{trial="adding-partitions"}`
shows the partition count next to the share.

### What to look for

The line sits at 0 while the topic has 3 partitions and jumps once, when the
second round of writes finishes. The value is the same on every run: the keys
and the hash do not change.
