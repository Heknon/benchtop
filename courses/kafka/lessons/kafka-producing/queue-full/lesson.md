---
title: Queue full
summary: Handle BufferError by letting the producer drain its queue, instead of dropping records.
kind: code
stage: failure
minutes: 8
concepts: [producer-backpressure]
assumes: [Delivery reports, poll and flush]
sources:
  - target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/clients/producer/ProducerConfig.java#BUFFER_MEMORY_CONFIG
  - target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/clients/producer/ProducerConfig.java#MAX_BLOCK_MS_CONFIG
  - target/confluent_kafka-2.16.2/src/confluent_kafka/cimpl.pyi
kafka:
  topics:
    - {name: clicks, partitions: 3}
runtime:
  timeout: 60
hints:
  - Read the `queue full` lines in the output, and compare the topic's record count with 20000.
  - The exception means "no room right now". What frees room in the local queue, and which call lets that happen from your thread?
  - After making room, which record still needs to be produced?
checks:
  - id: no-gaps
    type: records
    title: "Every click from 0 to 19999 is on `clicks`"
    topic: clicks
    sequence: seq
    from: 0
    to: 19999
    pass: "Every `seq` from 0 to 19999 is on `clicks`: none was dropped when the queue was full."
  - id: once
    type: records
    title: Each click is on the topic once
    topic: clicks
    count: 20000
    unique: seq
    pass: "`clicks` holds exactly 20000 records, each `seq` once."
  - id: clean
    type: exit
    title: The program exits cleanly
---

A click tracker reads user events in a tight loop and pushes them to Kafka.
During a traffic spike, `produce()` starts raising
`BufferError: Local: Queue full`. To stop the service from crashing, someone
wraps `produce()` in `try/except BufferError:` and logs a warning. The crashes
disappear—and quietly, thousands of clicks never reach the topic.

The local queue that `produce()` writes into is bounded on purpose. If your
code generates records faster than the network and brokers can absorb them, an
unbounded queue would consume all RAM until the OS killed the process.
Librdkafka enforces two limits:

- **`queue.buffering.max.messages`** (100,000 records by default)
- **`queue.buffering.max.kbytes`** (1,048,576 KB = 1 GB by default)

The moment either limit is full, `confluent-kafka`'s `produce()` refuses the
record and raises `BufferError` immediately—it *never* blocks. That record was
not queued and will not be sent unless your code tries again.

```text
App loop (fast)        Local queue (capped)       Broker
produce() ─────────> [######## FULL ########] ─> (draining)
  ▲ BufferError!                                    │
  └── poll(0.1) serves reports & frees slots <──────┘
```

This is a key difference from the Java Kafka client, whose equivalent limit is
`buffer.memory`: Java's `send()` automatically blocks for up to `max.block.ms`
waiting for space before throwing. In `confluent-kafka`, you write that wait
yourself by calling `poll()` to drain completed delivery reports and give the
background I/O thread time to send queued batches:

```python
while True:
    try:
        producer.produce(TOPIC, value=record)
        break
    except BufferError:
        producer.poll(0.1)  # drain reports, wait briefly, retry same record
```

Look closely at what that loop achieves:

1. `produce()` fails with `BufferError` when the queue is full—the record is
   still held in your local `record` variable.
2. `poll(0.1)` waits up to 100 ms, serving any delivery reports that arrive and
   freeing their slots in the local queue.
3. The loop retries the *exact same* `record` until it fits, then breaks.

This pattern is **backpressure**: instead of dropping data or growing memory
without bound, your producer automatically slows down to match the rate the
cluster can accept.

> [!TIP]
> In a request-handling API that cannot stall indefinitely during a cluster
> outage, cap the number of `BufferError` retries (or total wait time) and
> return a `503` or spill to durable storage once that budget is exceeded.

## Common traps

- **Catching `BufferError` and continuing the loop.** Swallowing the exception
  silently discards that record—it never enters the queue, so no delivery
  report or broker error will ever tell you it was lost.
- **Retrying `produce()` without calling `poll()`.** A tight `except
  BufferError: continue` loop burns 100% CPU while the queue stays full,
  because completed delivery reports are never served and slots take longer to
  clear.
- **Treating a bigger queue limit as the fix.** Raising
  `queue.buffering.max.messages` buys a few seconds of buffer at the cost of
  more RAM, but any sustained burst faster than the cluster will still fill it.

## Try it

The starter produces 20,000 clicks through a local queue capped at 1,000
records, and skips each click that hits `BufferError`. Replace the skip with a
backpressure loop that polls for room and retries the same record, counting how
many times it had to wait (`waits`), so all 20,000 clicks land on `clicks`
exactly once.

### What to look for

The starter drops roughly 19,000 of the 20,000 clicks and prints `queue full`
warnings. Your fixed run prints no `queue full` lines, outputs the final JSON
with a positive `queue_full_waits` count and `still_queued: 0`, and puts every
`seq` from `0` to `19999` on `clicks` with no gaps and no duplicates.
