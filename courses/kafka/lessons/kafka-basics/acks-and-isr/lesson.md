---
title: acks, replicas and min.insync.replicas
summary: Create a topic that survives a broker loss and a producer whose delivery reports mean the replicas have the record.
kind: code
stage: happy
minutes: 8
concepts: [replication-acks]
assumes: [Your first records]
sources:
  - target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/clients/producer/ProducerConfig.java#ACKS_CONFIG
  - target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/common/config/TopicConfig.java#MIN_IN_SYNC_REPLICAS_CONFIG
kafka:
  topics:
    - {name: payments, create: false}
runtime:
  timeout: 45
hints:
  - Compare the topic in the run's panel with what the lab has (three brokers). How many brokers hold each partition?
  - "`min.insync.replicas` is a topic config; set it when you create the topic, next to the partitions and replication."
  - The offset in a delivery report comes from the broker's answer. Which `acks` setting never waits for an answer?
checks:
  - id: replicas
    type: topic
    title: "`payments` keeps 3 copies of each partition"
    topic: payments
    replication: 3
    pass: "`payments` has replication factor 3: every partition lives on all three brokers."
  - id: min-isr
    type: topic
    title: "`payments` refuses acks=all writes with fewer than 2 in-sync replicas"
    topic: payments
    config: {min.insync.replicas: "2"}
    set_on_topic: true
    hint: A value inherited from the broker's default can change under you; set it on the topic.
    pass: "`payments` has `min.insync.replicas=2`, set on the topic itself."
  - id: written
    type: records
    title: "All 50 payments are on the topic"
    topic: payments
    sequence: seq
    from: 0
    to: 49
    count: 50
    pass: "`payments` holds all 50 payments, seq 0 to 49."
  - id: acknowledged
    type: output
    title: Every delivery report succeeded and carries the broker's offset
    lines: 50
    line_regex: "^delivered seq=\\d+ offset=\\d+$"
    pass: All 50 delivery reports succeeded, each with the offset the leader assigned.
  - id: counted
    type: output
    title: Your counts say 50 delivered, 0 failed
    json: {delivered: 50, failed: 0}
    pass: 'The program counted {"delivered": 50, "failed": 0}.'
---

A team runs payments on a topic created on a developer laptop, with one
replica. In production the broker holding it restarts, and for two minutes
every write fails; then a disk dies and the partition is gone. Nobody chose
that: one replica was the default on the laptop.

**Replication** keeps copies of each partition on several brokers. One copy is
the **leader**, which takes all writes; the others are **followers** that fetch
from it. The followers that are caught up (within `replica.lag.time.max.ms`,
10 s on this lab) form the **in-sync replica set**, the ISR. If the leader dies,
a member of the ISR takes over.

The producer's `acks` decides when a write counts as done:

| `acks` | The leader answers when | A leader crash right after can lose it? |
|---|---|---|
| `0` | never; the producer doesn't wait | yes, and failures go unseen |
| `1` | it has written the record itself | yes, if followers had not copied it |
| `all` (`-1`) | every replica in the ISR has it | not while one ISR member survives |

`acks=all` waits for the *current* ISR, which can shrink to just the leader. The
topic config `min.insync.replicas` sets a floor: with fewer replicas in sync
than that, the leader refuses `acks=all` writes with `NOT_ENOUGH_REPLICAS`, a
retriable error. The usual production pair is replication factor 3 with
`min.insync.replicas=2`: one broker can be down and writes go on, each landing
on at least two brokers.

```python
NewTopic(TOPIC, num_partitions=3, replication_factor=3, config={"min.insync.replicas": "2"})
Producer(kafkalab.client_config(acks="all"))
```

The delivery report tells you the outcome of each record. With `acks=all` a
success means every in-sync replica, at least two, has it; `msg.offset()` is the
offset the leader assigned. With `acks=0` there is no answer to report, and the
offset is always -1.

## Common traps

- **One replica.** Everything works until that broker restarts. Replication is
  set when the topic is created; changing it later means a partition
  reassignment.
- **`min.insync.replicas` equal to the replication factor.** With 3 and 3,
  one broker restarting drops the ISR to 2 and every `acks=all` write fails
  with `NOT_ENOUGH_REPLICAS` until it is back. Leave room for one broker to be
  down. (On Kafka 4.3 a value *above* the replica count is capped at the replica
  count: a one-replica topic with `min.insync.replicas=2` accepted all 50
  `acks=all` writes on this lab, with no redundancy at all.)
- **`acks=0` for speed.** Every report succeeds, offsets read -1, and a
  refused write looks the same as a stored one.

## Try it

The starter creates `payments` and writes 50 payments to it, counting delivery
reports. Make the topic keep three copies with `min.insync.replicas=2`, and make
the producer wait for the in-sync replicas.

### What to look for

Fifty `delivered` lines with real offsets and a final count of 50 delivered, 0
failed. In the run's panel each partition lists three brokers in its ISR.
