---
title: Zombies and fencing
summary: Recognise a fenced transactional producer as fatal, stop the instance at once, and let the newer instance finish its work without gaps or duplicates.
kind: code
stage: failure
minutes: 10
concepts: [zombie-fencing, eos-pipeline]
assumes: [Consume, transform, produce exactly once]
sources:
  - target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/common/protocol/Errors.java
  - target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/clients/producer/internals/TransactionManager.java
kafka:
  topics:
    - name: orders
      partitions: 2
      seed: {count: 600, key: "o-{i}", value: {order_id: "o-{i}", net: "{10 + i % 50}"}}
    - {name: invoices, partitions: 2}
  groups: [invoicer]
runtime:
  timeout: 90
  instances: 2
  stagger_s: 5
hints:
  - "Pod 2 calls `init_transactions()` with the same transactional id while pod 1 is in the middle of a transaction. What happens to pod 1's open transaction, and to every call pod 1 makes afterwards?"
  - "`KafkaError.fatal()` tells you whether a producer can still be used. If it cannot, what should the process do with the partitions it holds?"
checks:
  - id: complete
    type: compare
    title: Under read_committed, invoices match orders one-to-one
    topic: orders
    field: order_id
    other: invoices
    other_field: order_id
    isolation: read_committed
    pass: Every one of the 600 orders has exactly one committed invoice.
  - id: zombie-stopped
    type: output
    title: Pod 1 reported the fencing and stopped
    regex: "^\\[1\\] .*fenced.*exiting"
    fail: "Pod 1 did not print that it was fenced and exiting."
  - id: takeover
    type: records
    title: Pod 2 wrote committed invoices
    topic: invoices
    isolation: read_committed
    where: {pod: "2"}
    count: ">=1"
---

During a rolling deploy, a new invoicer pod starts while the old pod is still
running—or an old pod wakes up from a long pause after the cluster already
replaced it. Both pods were launched for the same worker slot (`invoicer-a`),
so both use the same `transactional.id`. The old pod is now a **zombie**: a
replaced instance that does not know it is dead and is still trying to process
orders and commit invoices.

If Kafka allowed both instances to keep committing, they would write duplicate
invoices for the same orders and corrupt the stream.

## How Kafka fences zombies with producer epochs

Kafka's transaction coordinator tracks a monotonically increasing **epoch**
number for every `transactional.id`. Whenever a producer calls
`init_transactions()`, two things happen atomically on the broker:

1. **The epoch bumps** (for example, from `0` to `1`).
2. **Any open transaction from the old epoch is aborted.**

From that moment on, every broker rejects any request carrying the stale epoch
`0`. The old pod is **fenced**:

```text
pod 1 (epoch 0): init ── txn ── txn ── open txn ──X FENCED!
                                         ^
pod 2 (epoch 1):               init() ───┘ aborts pod 1's txn
                               and bumps epoch to 1
```

Once a producer is fenced, it enters a **fatal** state and can never be used
again—every subsequent call on that producer fails. In `confluent-kafka`
(`librdkafka`), transactional methods such as `send_offsets_to_transaction()`
and `commit_transaction()` raise a `KafkaException` whose error has
`err.fatal() == True`, while `produce()` can raise a `KafkaException` with
`err.code() == KafkaError._FATAL` (where `err.fatal()` is `False`). Checking
both catches fencing no matter which call hits it first.

## What the fenced instance must do

A fenced instance cannot recover its in-flight transaction. Its only safe job
is to stop immediately and release its partitions so the newer instance can
take over:

```python
from confluent_kafka import KafkaError, KafkaException

except KafkaException as e:
    err = e.args[0]
    if not (err.fatal() or err.code() == KafkaError._FATAL):
        raise
    print(f"pod {pod}: fenced by a newer instance, exiting")
    consumer.close()   # leave the group immediately so partitions rebalance
    sys.exit(1)
```

Calling `consumer.close()` before exiting is critical. Until the zombie leaves
the consumer group, it holds onto its partition assignment (blocking pod 2
until `session.timeout.ms` expires). Because pod 2 already aborted pod 1's open
transaction, none of that batch's invoices or offsets were committed—so as soon
as pod 2 receives those partitions, it reprocesses the aborted batch cleanly
with no gaps and no duplicates.

> [!WARNING]
> Never catch a fencing error and "recover" by creating a new producer with a
> fresh random `transactional.id`. The consumer's in-memory position has
> already moved past the aborted batch, so continuing with a new producer
> silently skips those orders forever—and leaves two active writers racing
> each other.

## Common traps

- **Re-creating the producer with a new `transactional.id`.** This defeats
  fencing completely: the zombie skips the aborted batch and keeps writing
  alongside the replacement pod.
- **Logging the error and continuing the loop.** A fatal producer will fail on
  every subsequent call, while the process stays alive in the consumer group
  and stalls its partitions.
- **Treating fatal errors and abortable errors the same way.** Transient
  abortable errors (such as a commit timeout) can be recovered by calling
  `abort_transaction()` and retrying; a fatal error like fencing means the
  producer is permanently dead and the process must exit.

## Try it

Two instances of your program run with the same `transactional.id`; pod 2
starts 5 seconds after pod 1. The starter catches `KafkaException`, creates a
brand-new producer with a timestamped `transactional.id`, and keeps going—which
breaks both completeness and takeover.

Update the error handler so that when a fatal fencing error occurs, the fenced
pod:
1. Prints a message stating it was fenced and is exiting (for example,
   `f"pod {pod}: fenced by a newer instance, exiting"`).
2. Closes its consumer immediately so partitions rebalance to pod 2.
3. Exits with a non-zero status code (`sys.exit(1)`).

### What to look for

Pod 1 logs that it was fenced and exits; pod 2 takes over the remaining
partitions (starting from the batch pod 1 never committed) and finishes with
all 600 orders invoiced exactly once under `read_committed`.

