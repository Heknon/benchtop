---
title: Commit after processing
summary: Make a consumer that is killed in the middle of a batch lose nothing when it starts again.
kind: code
stage: failure
minutes: 10
concepts: [offset-commits, delivery-semantics]
assumes: [The poll loop]
sources:
  - target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/clients/consumer/ConsumerConfig.java#ENABLE_AUTO_COMMIT_CONFIG
  - target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/clients/consumer/ConsumerConfig.java#AUTO_COMMIT_INTERVAL_MS_CONFIG
kafka:
  topics:
    - name: orders
      partitions: 2
      seed: {count: 200, key: "o-{i}", value: {order_id: "o-{i}", amount: "{10 + i % 90}"}}
  groups: [payments]
  watch: [payments]
runtime:
  timeout: 70
  crash: {after_s: 4, instances: [1]}
hints:
  - The lab kills your program about four seconds in and starts it again. Where does the second start begin reading?
  - "With auto-commit on, the client commits the offsets of the records it has handed to you, on a timer. Compare that with the records you had actually finished when the kill came."
checks:
  - id: none-lost
    type: compare
    title: Every order on `orders` reached the sink, across the crash
    topic: orders
    field: order_id
    sink: true
    allow_extra: true
    pass: All 200 orders are in the sink after the kill and the restart.
  - id: restarted
    type: sink
    title: The program was killed and processed orders on both starts
    attempts: 2
  - id: committed
    type: group
    title: "`payments` finished with its offsets at the end of `orders`"
    group: payments
    topic: orders
    committed: end
---

A payments consumer pulls orders in batches of 100, charges each customer's
card, and leaves Kafka's default auto-commit enabled on a one-second timer. One
afternoon, the pod runs out of memory and is killed mid-batch. Kubernetes
restarts it, lag drops back to zero, and every alert clears—except dozens of
customers were never charged. No error was ever logged.

## Committed offset vs. current position

To see how records vanish without a trace, separate two numbers the consumer
tracks for every partition:

1. **Current fetch position**: the offset of the next record `poll()` or
   `consume()` will hand to your code. It advances the moment a batch is
   returned to your loop—*before* you do any work on those records.
2. **Committed offset**: the checkpoint saved on the broker for the consumer
   group. After a crash or restart, the group resumes from here.

With `enable.auto.commit=True` (the default), a background timer commits the
consumer's current fetch position every `auto.commit.interval.ms` (5 seconds by
default). The client has no idea whether your code has finished charging card
#1 or card #100—it only knows which offsets it already handed to you.

```text
consume(100) -> o-0..o-99   charging o-40 ... KILLED
   |                              |
   +-- auto-commit: offset 100 -->|  restart resumes at 100
                                 o-41..o-99 silently skipped
```

Because the timer committed offset 100 while the consumer was still on `o-40`,
the restarted consumer starts at `o-100` and never sees `o-41` through `o-99`.
That failure mode is **at-most-once** delivery: a record is processed once, or
not at all.

## Commit only what you finished

To prevent silent data loss, disable auto-commit and call `commit()` yourself
only *after* the work for a batch has succeeded:

```python
consumer = Consumer(kafkalab.client_config(
    group_id=kafkalab.group("payments"),
    enable_auto_commit=False,
    auto_offset_reset="earliest",
))
consumer.subscribe([kafkalab.topic("orders")])

for msg in batch:
    process(msg)
consumer.commit(asynchronous=False)
```

Walk through how each piece changes what happens on a crash:

- `enable_auto_commit=False` stops the client from advancing the group's
  committed offset behind your back.
- The `for msg in batch` loop finishes charging every order in the batch before
  any offset is committed.
- `consumer.commit(asynchronous=False)` commits the next offset after the last
  returned record on each partition, and blocks until the broker confirms the
  commit.

Now if the process is killed at `o-40`, the commit never ran. When the consumer
restarts, it resumes from the start of the unfinished batch and re-processes
`o-0` through `o-40`, then finishes `o-41` through `o-99`. Zero orders are
lost, at the cost of replaying the in-flight prefix: **at-least-once**
delivery. Downstream systems handle those duplicates by making writes
idempotent (for example, keying charges by `order_id`).

> [!TIP]
> `commit(asynchronous=False)` waits for broker confirmation, which is simple
> and predictable. Inside a high-throughput loop, `asynchronous=True` avoids
> blocking on every batch because a dropped async commit is superseded by the
> next successful one—just pair it with a synchronous commit on shutdown or
> partition revocation.

## Common traps

- **Leaving auto-commit on with batches or worker threads.** Even with a short
  batch, if processing takes longer than `auto.commit.interval.ms`, the timer
  commits records your code has not reached yet. Any crash between that timer
  tick and the end of the batch permanently skips those records.
- **Calling `commit()` right after `consume()`.** Committing before your loop
  processes the batch reproduces auto-commit by hand—you still get at-most-once
  delivery.
- **Disabling auto-commit and forgetting to call `commit()`.** Everything runs
  fine until a restart or rebalance, at which point the group's committed
  offset has never moved and the consumer reprocesses the entire topic from its
  starting point.

## Try it

`orders` holds 200 orders across two partitions. About four seconds into your
run—right in the middle of a batch—the lab kills your consumer process and
starts it a second time.

Update the starter so that:

1. Auto-commit is disabled so unfinished records are never marked done early.
2. Offsets are committed synchronously only after the entire batch has been
   processed and written to `kafkalab.sink()`.

### What to look for

After the kill and restart, all 200 unique orders should appear in the sink,
with some orders recorded twice (the ones from the batch that was interrupted
mid-flight). In the run panel, the `payments` group's committed offsets should
reach the end of both partitions.
