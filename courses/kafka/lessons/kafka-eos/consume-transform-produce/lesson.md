---
title: Consume, transform, produce exactly once
summary: Commit a consumer's offsets inside the producer's transaction with send_offsets_to_transaction, so a pipeline killed mid-batch writes each output record exactly once.
kind: code
stage: options
minutes: 12
concepts: [eos-pipeline]
assumes: [The transactional producer]
sources:
  - target/confluent_kafka-2.16.2/src/confluent_kafka/cimpl.pyi
  - target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/clients/producer/internals/TransactionManager.java
kafka:
  topics:
    - name: orders
      partitions: 2
      seed: {count: 400, key: "o-{i}", value: {order_id: "o-{i}", net: "{10 + i % 50}"}}
    - {name: invoices, partitions: 2}
  groups: [invoicer]
runtime:
  timeout: 90
  crash: {after_s: 4}
hints:
  - "After the restart the group resumes at its committed offset. Which invoices were already written past that offset?"
  - "The producer can commit the consumer's offsets for you, as part of the transaction: `send_offsets_to_transaction(offsets, consumer.consumer_group_metadata())`."
  - "Commit the next offset to read, which is what `consumer.position()` returns, not the offset of the last record."
checks:
  - id: one-to-one
    type: compare
    title: Under read_committed, invoices match orders one-to-one
    topic: orders
    field: order_id
    other: invoices
    other_field: order_id
    isolation: read_committed
    pass: Every order has exactly one committed invoice, after the kill and the restart.
  - id: no-duplicates
    type: records
    title: No order was invoiced twice
    topic: invoices
    isolation: read_committed
    count: 400
    unique: order_id
  - id: crashed
    type: sink
    title: The pipeline was killed and started again
    where: {event: start}
    attempts: 2
    pass: The pipeline was killed after 4 s and started again.
---

The invoicer reads `orders`, computes totals, writes `invoices`, and commits
its offsets after every 50 orders. It is killed between writing a batch and
committing it. After the restart it reads those orders again and writes their
invoices again. Making the producer idempotent does not help: the restarted
process is a new producer, and the second invoice is a new record.

## Two writes that must be one

The output records go to `invoices`; the consumer's offsets go to
`__consumer_offsets`. Both are Kafka partitions, so one Kafka transaction can
cover both:

```python
producer.begin_transaction()
for msg in batch:
    producer.produce(INVOICES, value=transform(msg))
positions = consumer.position(consumer.assignment())
producer.send_offsets_to_transaction(positions, consumer.consumer_group_metadata(), 30)
producer.commit_transaction(30)
```

`send_offsets_to_transaction` writes the offsets as part of the transaction;
they become the group's committed offsets only if the transaction commits. If
the process dies first, the output is aborted and the offsets were never
committed: the restart reads the same orders and writes their invoices in a
new transaction, and read_committed readers see one copy.

The pieces that make it work:

| Setting or call | Why |
|---|---|
| `transactional.id` on the producer | `init_transactions()` aborts the killed instance's open transaction |
| `enable.auto.commit=false` | offsets are committed only by the transaction |
| `consumer.position(...)` | the next offset to read, which is what a commit stores |
| `consumer_group_metadata()` | ties the offsets to the group generation, so a member that lost its partitions cannot commit them |
| `isolation.level=read_committed` downstream | otherwise readers see the aborted copies |

## Common traps

- **Committing offsets with the consumer after the transaction.** Back to two
  writes: a kill between them repeats the batch.
- **Committing the last record's offset.** That re-reads one record per
  partition after every restart.
- **Forgetting the readers.** The aborted invoices are on the topic; only
  read_committed consumers skip them.
- **Side effects outside Kafka.** An email sent while transforming is not
  covered by the transaction and is sent again on replay.

## Try it

The starter writes invoices with an idempotent producer and commits offsets
with the consumer every 50 orders; it is killed after 4 seconds. Make each
batch one transaction that holds the invoices and the consumer's offsets, so
that under read_committed every order has exactly one invoice.

### What to look for

Read `invoices` in the run's panel with read_committed: 400 records. Read
uncommitted, there are more: the invoices of the transaction the kill left
open, aborted when the restarted program called `init_transactions()`.
