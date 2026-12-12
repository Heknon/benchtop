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
      seed: {count: 200, key: "o-{i}", value: '{{"order_id": "o-{i}", "amount": {10 + i % 90}}}'}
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

A payments consumer reads orders in batches of 100, charges each card, and lets
the client commit offsets in the background every second. One day the pod is
OOM-killed. It restarts, catches up, the lag goes back to zero, and a few dozen
customers are never charged. Nothing logged an error.

## What auto-commit commits

With `enable.auto.commit=true` (the default) the client commits, every
`auto.commit.interval.ms` (5000 by default), the offsets of the records it has
**returned to you**. The Java doc string of `enable.auto.commit` says only "the
consumer's offset will be periodically committed in the background"; it does not
wait for your code to finish anything. librdkafka stores a record's offset as
soon as `poll()` or `consume()` hands it over.

```text
consume() -> o-0 .. o-99      processing o-40 ... killed
   |                                  |
   +-- auto-commit: offset 100 ------>|  restart reads from 100
                                         o-41 .. o-99 never processed
```

After the restart the group resumes from its committed offset, so whatever was
committed but not finished is skipped. That is **at-most-once**: each record is
processed once or not at all.

## Commit what you finished

Turn auto-commit off and commit yourself, after the work is done:

```python
consumer = Consumer(kafkalab.client_config(
    group_id=kafkalab.group("payments"), enable_auto_commit=False, ...))
...
for msg in batch:
    process(msg)
consumer.commit(asynchronous=False)
```

`commit()` with no arguments commits the position after the last record
returned, which after the loop is exactly what you processed. A kill now lands
before the commit: the restart reads the unfinished batch again. Some orders are
processed twice and none are lost: **at-least-once**. The duplicates are the
price, and the eos track shows how to make them harmless.

`asynchronous=False` waits for the broker to confirm. An asynchronous commit is
cheaper; a lost one is repaired by the next.

## Common traps

- **Auto-commit with batches or worker threads.** The timer commits records you
  have not touched yet.
- **Committing before processing.** Calling `commit()` right after `consume()`
  is auto-commit by hand.
- **Never committing.** Everything is processed again after each restart; the
  group's committed offsets stay where they were.

## Try it

The lab kills the starter about four seconds after it starts, in the middle of a
batch, and starts it once more. Change the starter so that the restart processes
every order the first start had not finished.

### What to look for

The sink holds every one of the 200 orders, and some of them twice: the part
of the batch that was in flight, 59 orders in one run on this lab. The group's committed offsets reach the end of both
partitions.
