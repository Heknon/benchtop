---
title: Choosing a consumption pattern
summary: Decide between a consumer group, in-process parallelism, a share group and retry topics from what the records need, not from habit.
kind: quiz
stage: judgment
minutes: 6
concepts: [consumer-groups, share-groups, retry-dlt, consumer-concurrency]
assumes: [The poll loop]
sources:
  - target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/clients/consumer/KafkaShareConsumer.java
  - target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/clients/consumer/ConsumerConfig.java#GROUP_ID_CONFIG
quiz:
  questions:
    - id: ledger
      prompt: |
        A ledger service applies deposits and withdrawals. Two events for the same account
        must be applied in the order they were produced; events for different accounts are
        independent. The topic has 12 partitions, events are keyed by account id, and six
        pods keep up comfortably. Which pattern fits?
      options:
        - {id: group, label: "A consumer group: each partition, and so each account, is read by one member in order"}
        - {id: share, label: "A share group, so any free pod can take the next event of any account"}
        - {id: retry, label: "A consumer group that sends every failed event to a retry topic and moves on"}
        - {id: pool, label: "One pod with a thread pool that takes records in any order, to use all its cores"}
      answer: group
      explanation: "Per-key order is what a consumer group gives you: one member per partition, records in offset order. A share group hands records of one partition to several members at once, \"at the expense of record ordering\" (KafkaShareConsumer). A retry topic takes a failed withdrawal out of order, so later events of that account run first. Nothing here needs more than the group already does."
    - id: burst
      prompt: |
        Image jobs land on a 3-partition topic. Jobs are independent and take seconds each.
        Most of the day 3 workers are enough; during a nightly import you want 20. What
        lets the 20 workers all take jobs?
      options:
        - {id: share, label: "A share group: members take records, not partitions, so 20 members all fetch from 3 partitions"}
        - {id: members, label: "A consumer group with 20 members; the coordinator spreads the jobs across them"}
        - {id: static, label: "A consumer group with static membership, so new workers join without a rebalance"}
        - {id: cooperative, label: "A consumer group with the cooperative-sticky assignor, so nobody stops when workers join"}
      answer: share
      explanation: "In a consumer group a partition has one owner; members beyond the partition count get nothing (in the scaling experiment, 6 members on 4 partitions left 2 idle). Static membership and the assignor change how rebalances behave, not how many members can work. A share group delivers records of one partition to many members. Adding partitions would also work, but they can never be removed after the import."
    - id: flaky
      prompt: |
        Payments call a provider that sometimes times out for about a minute. A failed
        payment should be tried again later, at most a few times, and then reach a person.
        Payments for other customers must keep flowing meanwhile. What do you build?
      options:
        - {id: retrytopic, label: "A retry topic read after a delay, with an attempt count, then a dead-letter topic"}
        - {id: sleep, label: "A retry loop in the consumer that sleeps between attempts, then writes to a dead-letter topic"}
        - {id: release, label: "A share group that releases failed records, so the broker redelivers them later"}
        - {id: noncommit, label: "Not committing the failed record, so the group reads it again after a restart"}
      answer: retrytopic
      explanation: "The retry topic keeps the main partition moving and gives the provider time; the cap and the dead-letter topic end it. Sleeping in the loop holds up everything behind the record: in the retry-topics lab, 54 orders that would have worked first time waited behind the retries. A released share-group record is free again at once, so it can be redelivered in the same second and use up its delivery limit during the outage. An uncommitted offset is replayed only after a restart or rebalance, and it replays everything after it too."
    - id: slow
      prompt: |
        A consumer takes 200 ms per record on a 4-partition topic, keyed by customer, and
        per-customer order matters. Downstream systems depend on the partition count, so it
        cannot change. You need about eight times the throughput. What do you do?
      options:
        - {id: perkey, label: "Run per-key worker queues inside each consumer and commit only up to the oldest unfinished record"}
        - {id: more, label: "Run 32 consumers in the group, eight per partition"}
        - {id: share, label: "Switch to a share group with 32 members"}
        - {id: autopool, label: "Hand records to a 32-thread pool and keep auto-commit on"}
      answer: perkey
      explanation: "A group can use at most 4 members here. A share group gives up per-key order. A plain pool with auto-commit both reorders and loses work on a crash: in the parallel-processing lab that version lost 801 of 2000 events and applied some out of order. Routing each key to one worker keeps its order, and committing the lowest unfinished offset keeps a crash from skipping anything."
    - id: both
      prompt: |
        An analytics team wants to read the image-jobs topic with an ordinary consumer group
        while the workers keep their share group on it. What happens?
      options:
        - {id: independent, label: "Both get every record: groups of either kind read a topic independently"}
        - {id: split, label: "The records are split between the two groups, so each sees roughly half"}
        - {id: refused, label: "The consumer group cannot join, because the topic is in use by a share group"}
        - {id: acked, label: "The consumer group sees only the records the share group has already accepted"}
      answer: independent
      explanation: "A share group is one logical subscriber, like a consumer group. \"You can have multiple share groups and consumer groups independently consuming from the same topics\" (KafkaShareConsumer). Each keeps its own position or delivery state."
---

Every consumer you design answers four questions, whether you ask them or not.

**Does order matter, and per what?** Order across a whole topic, per key (an
account, a customer), or not at all. Kafka keeps order only within a
partition, and only as long as one reader handles that partition's records one
after another.

**How many workers do you need, compared with partitions?** Partitions are
fixed when you plan, but load is not. Look at what each option does with a
worker that has no partition of its own.

**What happens to a record that fails?** It can stop the partition, be
dropped, or be moved aside to come back later. Each choice costs something
different: latency for the records behind it, a lost record, or order.

**How much of this must survive a crash?** Every design has a point where the
offset or acknowledgement is recorded. Work done after that point and before
the next one is either lost or repeated.

The patterns combine. A consumer group can feed a retry topic, and a share
group can still write the records it rejects to a dead-letter topic.

## Common traps

- **Choosing a share group for speed when order matters.** It gives up record
  order across the whole partition, not only for the failing record.
- **Adding partitions as a scaling knob.** It changes which partition a key
  maps to, and partitions cannot be removed.
- **Treating the commit as an afterthought.** Most lost or duplicated records
  come from committing at the wrong moment, not from the pattern.
