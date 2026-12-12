---
title: Where ordering ends
summary: Five designs that look ordered. Decide which ones really keep an order's events in sequence.
kind: quiz
stage: failure
minutes: 5
concepts: [partition-ordering]
assumes: [Keys choose partitions]
sources:
  - target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/clients/producer/internals/BuiltInPartitioner.java
quiz:
  questions:
    - id: no-key
      prompt: |
        `order-events` has 6 partitions. The producer writes each event with no key, a
        few hundred milliseconds apart. One consumer, the only member of its group, reads
        all 6 partitions. Does it see order-7's `created` before its `paid`?
      options:
        - {id: always, label: "Always: one consumer reads the whole topic in write order"}
        - {id: maybe, label: "Not reliably: the two events can be on different partitions"}
        - {id: sticky, label: "Always: unkeyed records stick to one partition per producer"}
        - {id: never, label: "Never: unkeyed records are read newest first"}
      answer: maybe
      hint: "Where does the producer send a record that has no key, and does a consumer read across partitions in write order?"
      explanation: >-
        Without a key the producer picks a partition per batch (librdkafka sticks to one
        for a few milliseconds of traffic), so events produced apart land on different
        partitions. A consumer interleaves partitions as fetches return, so the order
        between partitions is whatever the fetches happen to be.
    - id: two-clients
      prompt: |
        A Python service writes `created` and a Java service writes `paid`, both keyed by
        order id, to the same 6-partition topic, each with its client's default settings.
        Are an order's two events on one partition?
      options:
        - {id: yes-same-key, label: "Yes: the same key always hashes to the same partition"}
        - {id: depends-hash, label: "Not necessarily: the two clients hash keys differently"}
        - {id: yes-broker, label: "Yes: the broker places records by key, not the client"}
        - {id: no-never, label: "No: two producers can never share one partition"}
      answer: depends-hash
      hint: "Which side of the connection computes the partition number, and is that computation the same in every client library?"
      explanation: >-
        The partition is chosen in the client. The Java client's BuiltInPartitioner uses
        murmur2 of the key bytes; librdkafka's default is a CRC32-based hash. Same key,
        different function, often a different partition. Set librdkafka's `partitioner`
        to `murmur2_random` when both must agree.
    - id: grow
      prompt: |
        A keyed topic grows from 3 to 6 partitions while orders are in flight. Order-7's
        `created` was written before the change and its `paid` after. A consumer group of
        6 reads the topic. Is `paid` guaranteed to be processed after `created`?
      options:
        - {id: yes-key, label: "Yes: both events carry the same key, so the same partition"}
        - {id: no-moved, label: "No: the key may now map to a different partition"}
        - {id: yes-copy, label: "Yes: Kafka copies old records to the key's new partition"}
        - {id: no-key-reset, label: "No: growing a topic deletes the keys of old records"}
      answer: no-moved
      hint: "The partition is computed from the key and one more number. What happened to that number?"
      explanation: >-
        The partition is hash modulo the partition count, so changing the count changes
        where many keys go. Old records stay where they were written. The two events can
        sit on different partitions, read by different members at different speeds.
    - id: thread-pool
      prompt: |
        One partition, keyed correctly. The consumer hands each record to a pool of 8
        threads and commits after the pool finishes each batch. Are order-7's events
        applied to the database in order?
      options:
        - {id: yes-partition, label: "Yes: they come off one partition, so they are in order"}
        - {id: no-threads, label: "Not reliably: the threads can finish in any order"}
        - {id: yes-commit, label: "Yes: committing per batch keeps the batch in order"}
        - {id: no-commit, label: "No: committing per batch reverses the records' order"}
      answer: no-threads
      hint: "Kafka hands the records over in order. What can change the order after `poll()` returns?"
      explanation: >-
        Kafka delivers the partition in order; what you do afterwards is yours. Parallel
        work on records of the same key reorders them. Keep per-key work on one worker,
        for instance by hashing the key to a thread.
    - id: one-partition
      prompt: |
        Which design keeps every order's events in order from producer to consumer?
      options:
        - {id: grow-key, label: "Keyed by order id, partitions added as load grows"}
        - {id: key-order, label: "Keyed by order id, partition count fixed, one hash"}
        - {id: many-groups, label: "Unkeyed records, and one consumer group per status"}
        - {id: timestamps, label: "Unkeyed records, reordered by timestamp when read"}
      answer: key-order
      multiple: false
      hint: "For each design, ask what could change a key's partition later, or reorder records after they are read."
      explanation: >-
        Keying by order id keeps each order on one partition while orders spread over
        many partitions for throughput, as long as the partition count and the hash stay
        the same. Adding partitions as load grows remaps keys mid-stream. Timestamps come
        from producer clocks, and a consumer can only reorder what it has buffered.
---

Kafka's ordering promise is narrow: records in one partition are read in the
order they were appended. Everything else, which partition a record goes to,
how a consumer reads several partitions, what happens after `poll()`, is up to
the producer's settings and your code.

Each question describes a design someone shipped. Read it as a chain from the
producer's partition choice to the consumer's processing, and find the first
link where two events of one order can be separated.
