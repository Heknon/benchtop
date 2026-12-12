---
title: Parallel processing without losing records
summary: Process records on a pool of worker threads, keep each account's events in order, and commit only what has finished, so a crash loses nothing.
kind: code
stage: failure
minutes: 12
concepts: [consumer-concurrency, offset-commits]
assumes: [Commit after processing]
sources:
  - target/confluent_kafka-2.16.2/src/confluent_kafka/cimpl.pyi
  - target/confluent_kafka-2.16.2/src/confluent_kafka/src/Consumer.c
kafka:
  topics:
    - name: events
      partitions: 2
      seed: {count: 2000, key: "account-{i % 8}", value: '{{"id": {i}, "account": "account-{i % 8}", "seq": {i // 8}}}'}
  groups: [ledger]
runtime:
  timeout: 90
  crash: {after_s: 8, instances: [1]}
hints:
  - "After the restart, the group resumes at its committed offset. What had the pool really finished when the kill came?"
  - "Two events of one account must never be processed at the same time. What decides which thread gets a record?"
  - Per partition, the safe offset to commit is the first one that is not finished yet.
checks:
  - id: none-lost
    type: compare
    title: Every event reached the sink, across the crash
    topic: events
    field: id
    sink: true
    allow_extra: true
    pass: All 2000 events are in the sink after the kill and the restart.
  - id: in-order
    type: sink
    title: Each account's events were processed in order (within each start)
    ordered_by: seq
    key: stream
    pass: Every account's events reached the sink in `seq` order on each start.
  - id: both-starts
    type: sink
    title: The program was killed and processed events on both starts
    attempts: 2
---

The ledger consumer applies account events: deposits, withdrawals, fees. One
event takes 20 to 80 ms, and one consumer per partition cannot keep up, so
someone hands the records to a pool of eight threads. Throughput goes up.
Then two things show up: a withdrawal processed before the deposit it depended
on, and after a pod restart a handful of events that were never applied at all.

## What a pool does to order and commits

A partition gives you records in order, one at a time. A pool of eight threads
takes them in that order but finishes them in any order: a fast event overtakes
a slow one, even for the same account. And the consumer's position has moved
past every record handed to the pool, so auto-commit commits records that are
still in a queue.

```text
partition 0: 100 101 102 103 104 105
pool:        done done  .   done  .  done
safe commit: 102  (everything below it is finished)
auto-commit: 106  (a crash now loses 102 and 104)
```

Three things fix it:

- **Route by key.** Give each worker its own queue and send every record of a
  key to the same worker: `hash(key) % workers`. One account's events then run
  one after the other; different accounts still run in parallel.
- **Commit finished prefixes.** Per partition, track the offsets handed out and
  not finished. The offset to commit is the smallest unfinished one, or one past
  the highest handed out when none is pending. Commit it with
  `consumer.commit(offsets=[TopicPartition(topic, p, offset)])`.
- **Back-pressure with `pause()`.** If the pool falls behind, the in-flight set
  grows without bound. `consumer.pause(consumer.assignment())` stops fetching
  while you keep calling `poll()` (which keeps the member alive);
  `resume()` starts it again.

All Kafka calls stay on the thread that polls. Workers report what they
finished through a queue, and the polling thread turns that into commits.

After a crash, the records between the committed offset and the highest
finished one are processed again: at-least-once. Some of them were finished,
so the sink sees them twice, and each account's sequence starts again a little
earlier on the second start. The order check therefore looks at each start
separately (the `stream` field joins account and start number).

## Common traps

- **`ThreadPoolExecutor.submit()` per record.** Order per key is gone.
- **Auto-commit, or committing the offset you just polled.** The commit runs
  ahead of the work, and a crash loses the gap.
- **Committing the highest finished offset.** Lower offsets may still be in a
  queue; commit up to the first unfinished one.

## Try it

`events` holds 2000 events for 8 accounts, each with a per-account `seq`. The
lab kills the program eight seconds after it starts and starts it again. Rework
the starter so every event reaches the sink, and each account's events are
processed in `seq` order within each start.

### What to look for

Every one of the 2000 ids in the sink, a few twice (10 in one run on this lab). The run's panel shows
`ledger` committed at the end of both partitions.
