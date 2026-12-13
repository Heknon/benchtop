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
      seed: {count: 2000, key: "account-{i % 8}", value: {id: "{i}", account: "account-{i % 8}", seq: "{i // 8}"}}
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

The `ledger` consumer applies account events—deposits, withdrawals, and fees—to
an accounting database. Each event takes 20 to 80 ms, and with only two
partitions, a single-threaded consumer cannot keep up with traffic. An engineer
hands every polled record straight to an 8-thread `ThreadPoolExecutor`.
Throughput jumps immediately—and then two subtle bugs hit production:

1. A withdrawal for `account-3` executes *before* the deposit it depended on,
   driving the account negative.
2. After a pod crash and restart, a handful of events vanish completely—never
   applied to the ledger at all.

## Why a naive thread pool breaks order and durability

A Kafka partition guarantees strict ordering, and the consumer's poll loop
reads records one by one in offset order. The moment you drop those records
into a shared thread pool, two invariants collapse:

- **Per-key ordering disappears.** Two events for `account-3` can land on
  different threads; if the second event is faster than the first, it finishes
  first.
- **Offsets run ahead of completion.** `poll()` advances the consumer's fetch
  position as soon as it hands a record to your loop. With auto-commit on (or
  by committing the highest completed offset), Kafka marks records "done" while
  earlier offsets are still sitting unfinished in worker queues.

```text
partition 0:   100   101   102   103   104   105
workers:       done  done   .    done   .    done

safe commit:   102  (everything below 102 is done)
auto-commit:   106  (crash loses 102 and 104!)
```

## Three building blocks for safe parallelism

You can process records concurrently *and* keep per-account ordering and
at-least-once delivery by combining three mechanisms:

1. **Shard work by key.** Instead of one shared pool queue, give each worker
   thread its own FIFO queue and route every record deterministically by key
   (for example, `hash(msg.key()) % workers`). Events for the same account
   always enter the same worker queue and run strictly in order, while
   different accounts run in parallel.
2. **Commit only finished contiguous prefixes.** For each partition, maintain a
   set of in-flight offsets handed to workers and remove each offset as workers
   report completion. The highest safe offset to commit is the **lowest
   unfinished offset** in that partition (or `highest_polled + 1` when no
   offsets are pending). Commit explicitly with
   `consumer.commit(offsets=[TopicPartition(topic, p, safe_offset)])`.
3. **Apply back-pressure with `pause()` and `resume()`.** If workers fall
   behind the poll loop, the in-flight queue grows without bound—and if you
   simply stop calling `poll()` to slow down, you breach
   `max.poll.interval.ms` and get kicked out of the group. Calling
   `consumer.pause(consumer.assignment())` stops fetching new records while
   letting your loop keep calling `poll()` to drive heartbeats and drain
   completed offsets. Once the backlog shrinks, call `consumer.resume(...)`.

> [!IMPORTANT]
> A Kafka `Consumer` is not thread-safe: keep `poll()`, `commit()`, `pause()`,
> and `resume()` on the single polling thread. Worker threads should only
> process records and push `(partition, offset)` completion tokens back to the
> poll thread through a thread-safe queue.

When a crash happens mid-flight, the restarted consumer resumes from the last
committed contiguous prefix. Any record that had already finished *above* an
unfinished gap (like offsets 103 and 105 in the diagram) will be replayed on
the second start—standard **at-least-once** behavior. Because each start
replays from that earlier offset, the ordering check verifies `seq` order
separately per start (using `stream`, which combines `account` and the attempt
number).

## Common traps

- **Submitting every record directly to `ThreadPoolExecutor.submit()`.** A
  shared executor schedules tasks across arbitrary threads, immediately
  scrambling per-key order whenever two events for the same account are in
  flight together.
- **Leaving auto-commit enabled (or committing the latest polled offset).**
  The committed offset races ahead of the worker queues; any crash permanently
  drops every record still waiting in memory.
- **Committing `max_finished_offset + 1`.** If offset 105 finished while offset
  102 is still running, committing 106 skips 102 if the pod dies before 102
  completes. Always commit the *contiguous prefix* up to the smallest
  unfinished offset.

## Try it

`events` holds 2000 events across 8 accounts, each carrying a monotonically
increasing `seq` per account. Eight seconds into your run, the lab kills your
process and starts it a second time.

Rework the starter so that:

1. Auto-commit is disabled and offsets are committed manually per partition
   only up to the contiguous finished prefix.
2. Records are routed deterministically by account key to dedicated per-worker
   queues so each account's events run in strict `seq` order.
3. In-flight work is bounded (using `pause()` / `resume()` if needed) and all
   `Consumer` calls remain on the poll thread.

### What to look for

After the crash and restart, all 2000 unique event IDs should appear in the
sink (with a small number of duplicates replayed from the in-flight gap),
every account's events should arrive in `seq` order within each start, and
`ledger` should finish committed at the end of both partitions.
