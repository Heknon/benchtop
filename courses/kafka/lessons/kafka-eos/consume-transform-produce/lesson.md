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

An invoicing service reads `orders`, computes tax and totals, writes the result
to `invoices`, and commits its consumer offsets every 50 orders. During a
deploy, the pod is killed right after flushing 50 invoices to Kafka and right
before calling `consumer.commit()`. When the replacement pod starts up, it
re-reads those same 50 orders and writes 50 duplicate invoices.

Turning on `enable.idempotence=True` does not prevent this. Producer
idempotence only deduplicates network retries within one live producer session;
the restarted pod is a brand-new producer sending brand-new records.

## Merging two writes into one transaction

Why did the crash create duplicates? Because the pipeline performed two
separate writes:

1. Writing output records to `invoices`.
2. Committing input offsets to Kafka's internal `__consumer_offsets` topic.

Because `__consumer_offsets` is itself a Kafka topic, a single Kafka
transaction can atomically cover **both**:

```text
                ┌───────────────────────────┐
orders ──poll──>│  ONE Kafka transaction:   │
                │  1. produce -> invoices   │──> [COMMIT]
                │  2. offsets -> __offsets  │    or [ABORT]
                └───────────────────────────┘
```

Instead of calling `consumer.commit()`, you hand the consumer's current
positions to the transactional producer right before committing:

```python
producer.begin_transaction()
for msg in batch:
    producer.produce(INVOICES, key=msg.key(), value=transform(msg))
positions = consumer.position(consumer.assignment())
producer.send_offsets_to_transaction(
    positions,
    consumer.consumer_group_metadata(),
    30,
)
producer.commit_transaction(30)
```

Walk through what happens if the pod is killed mid-batch:
1. The open transaction never receives a commit marker.
2. When the pod restarts with the same `transactional_id`, `init_transactions()`
   aborts that unfinished transaction.
3. Because the offsets were part of the aborted transaction, the consumer group
   never advanced past the batch. The restarted pod re-reads the same orders
   and writes them in a fresh transaction.
4. Downstream `read_committed` consumers skip the aborted batch and see every
   invoice **exactly once**.

Each piece of the setup has a specific job:

| Setting or call | Role in the guarantee |
|---|---|
| `transactional_id` + `init_transactions()` | Identifies the writer across restarts and aborts any open transaction left by a dead instance |
| `enable_auto_commit=False` | Prevents the consumer from committing offsets outside the transaction |
| `consumer.position(consumer.assignment())` | Returns the *next* offset to read for each assigned partition (what Kafka commits store) |
| `consumer.consumer_group_metadata()` | Attaches the consumer's group generation so a stale member that lost its partitions cannot commit |
| `isolation_level="read_committed"` downstream | Ensures readers hide aborted invoices and wait for committed batches |

> [!NOTE]
> Kafka's consume-transform-produce transactions only cover writes to Kafka
> partitions. If your transform step also sends an email or calls a payment
> gateway, aborting the Kafka transaction cannot undo that external call—a
> replay will trigger it a second time.

## Common traps

- **Still calling `consumer.commit()` after `commit_transaction()`.** That
  splits the output and the offset commit back into two separate writes,
  reopening the exact crash window that creates duplicate invoices.
- **Passing `msg.offset()` instead of `consumer.position()`.** Kafka committed
  offsets point to the *next* record to fetch. Committing the last processed
  offset causes every restart to re-read and re-invoice the last record of each
  partition.
- **Forgetting downstream `read_committed`.** The aborted invoices from the
  crashed run still exist on disk; any `read_uncommitted` consumer will read
  both the aborted copy and the retried copy.
- **Not filtering unassigned positions.** If a partition has not been consumed
  yet, `consumer.position()` can return a negative offset; passing only
  `tp.offset >= 0` (or calling `position()` after consuming a batch) avoids
  invalid offset errors.

## Try it

The starter reads 400 orders, writes invoices with a plain idempotent producer,
commits via `consumer.commit()` every 50 orders, and is killed after 4 seconds.

Convert the pipeline to a transactional consume-transform-produce loop:
1. Configure a stable `transactional_id` prefixed with `kafkalab.PREFIX` and
   call `init_transactions()` at startup.
2. Open a transaction for each batch, send the consumer's positions with
   `send_offsets_to_transaction()`, and commit the transaction (including any
   final partial batch when the loop exits).
3. Remove all direct `consumer.commit()` calls.

### What to look for

After the crash and restart, inspect `invoices` under `read_committed`: there
should be exactly 400 committed invoices matching the 400 orders one-to-one.
Under `read_uncommitted`, you will see more than 400 records—the extra ones are
the aborted batch from the killed run.

