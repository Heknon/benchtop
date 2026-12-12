---
title: Topic durability settings
summary: Judge replication factor, min.insync.replicas and unclean leader election for topics that cannot lose data, and for ones that can.
kind: quiz
stage: judgment
minutes: 5
concepts: [replication-acks, unclean-election]
assumes: [acks, replicas and min.insync.replicas]
sources:
  - target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/common/config/TopicConfig.java#UNCLEAN_LEADER_ELECTION_ENABLE_CONFIG
  - target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/common/config/TopicConfig.java#MIN_IN_SYNC_REPLICAS_CONFIG
quiz:
  questions:
    - id: two-down
      prompt: |
        `payments`: replication factor 3, `min.insync.replicas=2`, producers use `acks=all`.
        Two of the three brokers holding a partition go down. What happens to writes to it?
      options:
        - {id: refused, label: "They fail with NOT_ENOUGH_REPLICAS until a second replica is back"}
        - {id: accepted, label: "They succeed on the one remaining replica and sync later"}
        - {id: queued, label: "The broker queues them on disk until the others return"}
        - {id: rerouted, label: "The producer sends them to a partition that has replicas"}
      answer: refused
      hint: Count the in-sync replicas left and compare with the floor the topic sets.
      explanation: >-
        With one replica in sync, below the floor of 2, the leader refuses acks=all writes.
        The error is retriable, so the producer keeps retrying until its delivery timeout and
        then fails the records back to you. Consumers can still read what was committed.
    - id: maintenance
      prompt: |
        A team sets `min.insync.replicas=3` on a replication-factor-3 topic, to be "extra safe".
        What do they see during a routine rolling restart of the brokers?
      options:
        - {id: stalls, label: "acks=all writes fail each time one of the brokers restarts"}
        - {id: nothing, label: "Nothing: a rolling restart keeps every replica in sync"}
        - {id: loss, label: "A few acknowledged records are lost on each restart"}
        - {id: slower, label: "Writes are slower but always succeed during the restart"}
      answer: stalls
      hint: How many replicas are in sync while one broker is down?
      explanation: >-
        A restarting broker drops out of the ISR, leaving 2 of 3, below the floor of 3. Every
        acks=all write fails until it rejoins. One less than the replication factor leaves
        room for one broker to be down without refusing writes.
    - id: unclean
      prompt: What does `unclean.leader.election.enable=true` trade?
      options:
        - {id: loss, label: "Acknowledged records, for a leader when no in-sync replica is left"}
        - {id: latency, label: "Write latency, for faster elections when the leader is healthy"}
        - {id: order, label: "Per-key ordering, for spreading a hot partition over more brokers"}
        - {id: nothing, label: "Nothing: it only speeds up elections that would happen anyway"}
      answer: loss
      hint: Which replicas does a clean election pick from, and what is different about the others?
      explanation: >-
        A replica outside the ISR may be missing records the old leader acknowledged. Electing
        it brings the partition back sooner and silently drops those records; the old leader
        truncates them when it returns. It is off by default, and a per-topic setting a
        developer can turn on at creation time.
    - id: one-isr
      prompt: |
        A topic has replication factor 3 and `min.insync.replicas=1`. Producers use `acks=all`.
        Two followers fall out of the ISR during a network blip. What does a successful delivery report now mean?
      options:
        - {id: leader-only, label: "Only the leader has the record, as with acks=1"}
        - {id: three, label: "All three replicas have the record, as acks=all says"}
        - {id: two, label: "At least two replicas have it; acks=all never waits for fewer"}
        - {id: refused, label: "Nothing: with one replica in sync the write was refused"}
      answer: leader-only
      hint: acks=all waits for the current ISR. How large is it, and what floor did the topic set?
      explanation: >-
        acks=all waits for the in-sync replicas that exist right now, and the floor of 1 lets
        that be just the leader. If the leader then dies, those records are gone. The floor is
        what turns acks=all into "at least two copies".
    - id: logs
      prompt: |
        A topic carries debug logs that nobody minds losing, at high volume. Which settings fit?
      options:
        - {id: cheap, label: "acks=1, replication factor 2 or 3, unclean election allowed"}
        - {id: strict, label: "acks=all, replication factor 3, min.insync.replicas 3"}
        - {id: zero-rf1, label: "acks=all, replication factor 1, min.insync.replicas 2"}
        - {id: same, label: "Exactly what payments uses: one policy for every topic"}
      answer: cheap
      hint: Which option spends durability where it buys nothing, and which keeps the topic writable when brokers fail?
      explanation: >-
        Durability settings are per topic and per producer, so you can pay for them where
        loss matters. For loss-tolerant data, acks=1 cuts latency and allowing unclean election
        keeps the topic available when the ISR is gone. A single replica, though, makes every
        broker restart an outage for that partition.
---

Durability is set in two places. The producer's `acks` decides what it waits
for. The topic's settings decide what is there to wait for:

- `replication.factor`: how many brokers hold a copy of each partition.
- `min.insync.replicas`: the fewest in-sync replicas with which the leader
  still accepts an `acks=all` write. `TopicConfig` says a write with fewer is
  refused with `NotEnoughReplicas`.
- `unclean.leader.election.enable`: whether a replica *outside* the in-sync
  set may become leader "as a last resort, even though doing so may result in
  data loss". Off by default.

The **in-sync replicas** (ISR) are the leader plus the followers that have
caught up within `replica.lag.time.max.ms`. Every question below is a topic
someone configured. Work out, for each, how many copies exist when a write is
acknowledged and what happens when brokers go away.
