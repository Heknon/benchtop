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

A deploy goes wrong: the new invoicer pod starts while the old one is still
running, and both are configured as slot `a`, with the same
`transactional.id`. The old pod is now a **zombie**: an instance that the
system has replaced but that is still running and still trying to write. If
both could commit, each would write invoices for the same orders.

## How the broker fences

Every transactional id has an **epoch** at its transaction coordinator.
`init_transactions()` bumps it, and aborts any transaction the previous holder
of the id left open. From then on, the coordinator rejects requests with the
old epoch: the old producer is **fenced**.

```text
pod 1: init (epoch 0) -- txn -- txn -- txn --X  commit refused
pod 2:                  init (epoch 1): aborts pod 1's open txn
```

The error is `PRODUCER_FENCED`: "There is a newer producer with the same
transactionalId which fences the current one." Java's `TransactionManager`
moves to `FATAL_ERROR` on it. librdkafka logs `Fatal error: Local: This
instance has been fenced by a newer instance`, and the next call raises: in
this lab's runs that was `produce()`, with `KafkaError{code=_FATAL,...,
str="Unable to produce message: Local: Fatal error"}`, an error whose
`fatal()` is `False`; the transactional calls raise errors with `fatal()`
`True`. Check for both. A fatal producer cannot be used again: every later
call fails too.

## What the zombie must do

Exit, quickly, without committing anything:

```python
except KafkaException as e:
    err = e.args[0]
    if not (err.fatal() or err.code() == KafkaError._FATAL):
        raise
    print(f"pod {pod}: fenced by a newer instance, exiting")
    consumer.close()   # leave the group now, so the partitions move
    sys.exit(1)
```

Closing the consumer matters: until the zombie leaves the group, it keeps its
partitions, and no one else processes them. The open transaction it was in
was aborted by the newer instance, so its output is discarded and its offsets
were never committed; the next owner reprocesses those records.

## Common traps

- **Retrying with a new transactional id.** The zombie carries on, now
  unfenceable: its position is past the batch that was aborted, so those
  records are never written, and it can keep writing alongside the new pod.
- **Logging and continuing.** Every call fails, the process stays in the group,
  and its partitions stall.
- **Treating fatal and abortable errors the same.** An abortable error (for
  example a timeout) means abort this transaction and retry; a fatal one means
  stop.

## Try it

Two pods run your program; pod 2 starts 5 seconds after pod 1, with the same
transactional id. The starter catches the error, makes a new producer with a
fresh id, and carries on. Make pod 1 recognise the fatal error, print that it
was fenced and is exiting, close its consumer and exit with a non-zero code, so that pod 2 takes over and every
order gets exactly one committed invoice.

### What to look for

Pod 1's last line names the fencing error; pod 2 then processes the rest,
starting with the batch pod 1 never committed.
