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

A team launches a payments service using a topic creation script copied from a
developer's laptop, where `replication_factor=1`. Months later, the single
broker holding `payments` restarts for an OS patch — every payment write fails
for two minutes. Worse, if that broker's disk dies, the partition and its
records are gone permanently. Nobody deliberately chose "zero redundancy"; it
was simply the laptop default.

### Leaders, followers, and the ISR

**Replication** stores full copies of each partition on multiple brokers so a
single machine failure loses nothing. For every partition:

- One replica is the **leader**: all producer writes and consumer reads go to
  it.
- The other replicas are **followers**: they continuously fetch new records
  from the leader to stay up to date.
- The leader plus every follower that has kept up (within
  `replica.lag.time.max.ms`, 10 s in this lab) form the **in-sync replica set**
  (**ISR**). If the leader dies, Kafka elects a new leader from the ISR.

```text
producer --write--> [B1: Leader]   ---> [B2: Follower]
         <--ack---  (ISR: 1, 2, 3) ---> [B3: Follower]
```

### Producer `acks` and topic `min.insync.replicas`

The producer's `acks` setting controls *when* the leader sends back a delivery
acknowledgment:

| `acks` | The leader acknowledges when | Can a leader crash right after lose it? |
|---|---|---|
| `0` | never; the producer does not wait | yes, and failures go completely unseen |
| `1` | the leader has written to its own log | yes, if followers had not fetched it yet |
| `all` (`-1`) | every replica in the current ISR has it | no, as long as one ISR member survives |

There is a catch with `acks=all`: it waits for the *current* ISR, and if both
followers fall behind or go offline, the ISR shrinks to just the leader (size
1). At that moment, `acks=all` silently degrades to single-copy durability.

To prevent that, set `min.insync.replicas` on the topic. It sets a hard floor
on how many replicas must be in sync for the leader to accept an `acks=all`
write. If the ISR drops below that floor, the leader rejects writes with
`NOT_ENOUGH_REPLICAS` (a retriable error) rather than acknowledging an
under-replicated write.

> [!TIP]
> The standard production durability triad is **replication factor 3**,
> **`min.insync.replicas=2`**, and **`acks=all`**. One broker can be down for
> maintenance or a crash while writes keep succeeding — and every acknowledged
> record is guaranteed to live on at least two brokers.

### Configuring both sides in Python

```python
spec = NewTopic(
    TOPIC,
    num_partitions=3,
    replication_factor=3,
    config={"min.insync.replicas": "2"},
)
producer = Producer(kafkalab.client_config(acks="all"))
```

- `replication_factor=3` places a copy of each partition on all 3 brokers in
  this cluster.
- `config={"min.insync.replicas": "2"}` tells the broker to refuse `acks=all`
  writes if fewer than 2 replicas are in sync.
- `acks="all"` instructs the producer to wait until every in-sync replica has
  copied the record before firing the `on_delivery` callback (`report(err, msg)`
  in `starter.py`).
- Inside `report(err, msg)`, when `err is None`, `msg.offset()` is the real
  offset assigned by the leader. (With `acks=0`, the broker never replies, so
  `msg.offset()` is always `-1`.)

## Common traps

- **Leaving `replication_factor=1`.** Everything looks healthy until that
  broker restarts or loses a disk. Replication factor is chosen at topic
  creation; raising it later requires running a partition reassignment.
- **Setting `min.insync.replicas` equal to `replication_factor`.** With RF 3
  and `min.insync.replicas=3`, taking a single broker down for a routine
  rolling restart drops the ISR to 2 and halts every `acks=all` write with
  `NOT_ENOUGH_REPLICAS` until the broker returns. Always leave room for at
  least one broker to be down. (Also note: on Kafka 4.3, setting
  `min.insync.replicas` *higher* than the replication factor is capped at the
  replica count, so RF 1 with `min.insync.replicas=2` silently accepts writes
  with zero redundancy.)
- **Using `acks=0` for speed.** Every delivery callback reports success with
  offset `-1`, so network drops and broker rejections are invisible to your
  application.

## Try it

`starter.py` creates `payments` with 1 replica and produces 50 records with
`acks=1`, printing each delivery report and a final JSON summary. Update the
topic spec to keep **3 replicas** with **`min.insync.replicas=2`**, and update
the producer so every delivery report confirms all in-sync replicas received
the record.

### What to look for

You should see 50 `delivered seq=N offset=M` lines with non-negative offsets
and a final summary of `{"delivered": 50, "failed": 0}`. In the run's panel,
every partition of `payments` should list all 3 brokers in its ISR and show
`min.insync.replicas=2`.
