---
title: Choosing a partition count
summary: Size a topic's partitions from consumer parallelism, throughput and growth, and know what too many costs.
kind: quiz
stage: judgment
minutes: 6
concepts: [partition-count, consumer-groups]
assumes: [Keys choose partitions]
sources:
  - target/kafka_2.13-4.3.2/bin/kafka-topics.sh
quiz:
  questions:
    - id: idle
      prompt: A topic has 6 partitions. Its consumer group is scaled to 8 members. What do the members do?
      options:
        - {id: two-idle, label: "6 members get one partition each and 2 get none"}
        - {id: share, label: "All 8 share the 6 partitions, record by record"}
        - {id: split, label: "The broker splits 2 partitions so every member has one"}
        - {id: reject, label: "The group refuses the 7th and 8th members' join requests"}
      answer: two-idle
      hint: How many members of one group can read the same partition at the same time?
      explanation: >-
        Within a consumer group a partition is assigned to at most one member, so the
        partition count caps a group's parallelism. Extra members join, sit idle, and take
        over when another member leaves. Share groups (KIP-932) lift that limit at the cost
        of per-partition order.
    - id: throughput
      prompt: |
        Peak traffic on a topic is 40 MB/s. One consumer instance, doing its database
        writes, processes about 4 MB/s. Producers are not the bottleneck. What is the
        smallest partition count that lets one group keep up at peak?
      options:
        - {id: p4, label: "4"}
        - {id: p10, label: "10"}
        - {id: p20, label: "20"}
        - {id: p40, label: "40"}
      answer: p10
      hint: Divide the peak by what one member can process, then remember one member per partition.
      explanation: >-
        40 / 4 = 10 members, and each needs its own partition. In practice you round up for
        headroom and for keys that do not spread evenly; 10 is the floor.
    - id: growth
      prompt: |
        A keyed topic needs 6 partitions today. Traffic is expected to triple within two
        years, and consumers keep per-key state. What partition count do you create it with?
      options:
        - {id: six, label: "6 now, and add partitions when traffic grows"}
        - {id: eighteen, label: "18 or more now, so growth needs no change to the count"}
        - {id: one, label: "1 now, so ordering is total until traffic needs more"}
        - {id: auto, label: "Leave it to auto-creation, which sizes topics by load"}
      answer: eighteen
      hint: What happens to existing keys when partitions are added to a topic?
      explanation: >-
        Adding partitions remaps keys (hash mod count), splitting per-key state and order
        across the change. For keyed topics, choose the count for the expected peak up front.
        Unkeyed topics can grow later without that problem.
    - id: too-many
      prompt: Why not give every topic 1,000 partitions just in case?
      options:
        - {id: cost, label: "Each partition costs files, replicas and recovery time"}
        - {id: order, label: "Kafka stops keeping order when a topic has over 100"}
        - {id: limit, label: "The protocol caps a topic at 256 partitions"}
        - {id: keys, label: "Keys can only hash to the first 64 partitions"}
      answer: cost
      hint: Think about what a broker and a producer keep per partition.
      explanation: >-
        Every partition is a set of segment files and indexes on every replica, a leader to
        elect when a broker fails, a replication fetch to keep up, and in each producer a
        separate batch, so batches get smaller and requests less efficient as the count
        grows. Order within a partition is unaffected, and there is no small protocol cap.
    - id: divisible
      prompt: You expect to run the group with 2, 3, 4 or 6 members over time. Which count spreads partitions evenly in every case?
      options:
        - {id: p10, label: "10"}
        - {id: p12, label: "12"}
        - {id: p16, label: "16"}
        - {id: p18, label: "18"}
      answer: p12
      hint: For each count, work out how many partitions each member gets with 3 members and with 4.
      explanation: >-
        12 divides by 2, 3, 4 and 6, so every member gets the same number of partitions. With
        10 or 16, three members get 4, 3 and 3 (or 6, 5 and 5), and the busiest one sets the
        group's pace. 18 does not divide by 4.
---

A topic's partition count is chosen when the topic is created, with
`kafka-topics.sh --create --partitions N` or `NewTopic(num_partitions=N)`, and
it is the one setting that is hard to change later. It decides three things:

- **How far a consumer group can scale.** Each partition is read by at most one
  member of a group.
- **How the load spreads.** Producers spread records over partitions by key, or
  evenly without one; each partition is led by one broker.
- **Where keys live.** A key's partition is its hash modulo the count.

The count can be increased with `kafka-topics.sh --alter --partitions`, never
decreased. Each question below is a sizing decision a team made. Work from those
three facts, and from what a partition costs a broker.
