---
title: "Share groups: queues on Kafka"
summary: Let several consumers take records from one partition with a share group, and acknowledge each record as accepted, released for another try, or rejected.
kind: code
stage: options
minutes: 8
concepts: [share-groups]
assumes: [The poll loop]
sources:
  - target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/clients/consumer/KafkaShareConsumer.java
  - target/confluent_kafka-2.16.2/src/confluent_kafka/src/ShareConsumer.c
  - target/kafka-4.3.2-src/group-coordinator/src/main/java/org/apache/kafka/coordinator/group/GroupConfig.java
kafka:
  topics:
    - {name: jobs, partitions: 1}
  groups: [thumbnails]
runtime:
  timeout: 60
  instances: 2
hints:
  - "In the default acknowledgement mode, the next `poll()` accepts everything the last one returned. Which mode lets you decide per record?"
  - "There are three answers to give the broker: done, try again, and never. Which failure is which?"
checks:
  - id: accepted
    type: sink
    title: The 48 good jobs were accepted, each once
    where: {outcome: accept}
    count: 48
    unique: id
    pass: 48 jobs accepted, none of them delivered twice.
  - id: released
    type: sink
    title: The 6 cold-store jobs were released and redelivered up to the limit of 3
    where: {outcome: release}
    count: 18
    pass: "The 6 cold-store jobs were released 18 times in all: 3 deliveries each, the group's `share.delivery.count.limit`, then the broker gave up on them."
  - id: rejected
    type: sink
    title: The 6 TIFF jobs were rejected on their first delivery and not redelivered
    where: {outcome: reject, delivery: 1}
    count: 6
    unique: id
  - id: pod-1
    type: sink
    title: Pod 1 accepted jobs from the single partition
    where: {outcome: accept, pod: "1"}
    count: ">=5"
  - id: pod-2
    type: sink
    title: Pod 2 accepted jobs from the same partition
    where: {outcome: accept, pod: "2"}
    count: ">=5"
---

The thumbnail service reads image jobs from a topic with one partition. Jobs
take a while, so you add a second pod. In a consumer group that does nothing:
a partition belongs to one member, and the second pod sits idle. You could add
partitions, but these jobs have no order to keep. You want a queue: any free
worker takes the next job.

## A share group

A **share group** (KIP-932) hands records, not partitions, to its members.
The broker keeps, per partition, which records are free, which are
**acquired** by a member (locked for `share.record.lock.duration.ms`, 30 s by
default), and which are done. Several members fetch from the same partition
at once and get different records.

```python
consumer = ShareConsumer(kafkalab.client_config(
    group_id=kafkalab.group("thumbnails"),
    share_acknowledgement_mode="explicit",
))
consumer.subscribe([kafkalab.topic("jobs")])
for msg in consumer.poll(0.5):     # a batch, not one message
    ...
```

The Python client marks `ShareConsumer` as Preview in 2.16: it logs
`The share consumer is in "Preview" and is not recommended for production use`
when you create one.

## Saying what happened to each record

Each record you get must be acknowledged with one of three types:

| Type | Meaning | What the broker does |
|---|---|---|
| `ACCEPT` | processed | the record is done |
| `RELEASE` | could not process now | the record is free again, for any member |
| `REJECT` | will never work | the record is archived, no more deliveries |

In **explicit** mode you call `consumer.acknowledge(msg, AcknowledgeType.RELEASE)`
per record, and every record from a `poll()` must be acknowledged before the
next `poll()`. In the default, **implicit**, mode the next `poll()` (or
`commit_sync()`) accepts the whole previous batch, whatever happened to it.
Acknowledgements travel with the next `poll()`, `commit_sync()` or
`commit_async()`, so call `commit_sync()` before `close()`.

`msg.delivery_count()` says which delivery this is. The broker stops
redelivering a record after `share.delivery.count.limit` deliveries (5 by
default) and archives it. That and the start position are group configs, set
on the broker with `kafka-configs.sh --entity-type groups`, not client
settings. For this lesson the group is set to start at the earliest offset
(`share.auto.offset.reset`, whose default `latest` would skip the jobs already
on the topic) and to a limit of 3.

## Common traps

- **Implicit mode with failures.** A failed record is accepted by the next
  poll and never retried.
- **Releasing a record that can never succeed.** It comes back until the
  delivery limit, every time costing a member a full attempt.
- **One big batch.** A member acquires whole record batches. When this lab's
  60 jobs were written as one batch, one pod accepted all 48 good jobs and the
  other none; written one batch per job, the split was 23 and 25. The Java
  client's `share.acquire.mode=record_limit` caps that per poll; librdkafka
  2.16 has no such setting.
- **Expecting order.** Records from one partition are processed by several
  members at once, and released ones come back later.
- **Looking for it in `kafka-consumer-groups.sh`.** Share groups have their
  own tool, `kafka-share-groups.sh`, and the Python `AdminClient` in 2.16 does
  not list them.

## Try it

Two pods run your program against `jobs`, which has a single partition. Jobs
for images under `cold/` fail with a timeout every time; TIFF images are not
supported. Switch to explicit acknowledgement and accept, release or reject
each job, so that the good ones are accepted once, the cold ones are tried up
to the limit, and the TIFFs are tried once.

### What to look for

Both pods print and store jobs from the same partition. Each `cold/` job shows
up three times, with deliveries 1, 2 and 3, often on different pods.
