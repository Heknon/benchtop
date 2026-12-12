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

A click tracker produces in a tight loop. Under load it starts printing
`BufferError: Local: Queue full`. Someone wraps `produce()` in `try/except` and
logs the error, the exceptions stop, and the topic quietly misses a share of
the clicks.

The local queue that `produce()` appends to has limits, so a producer that is
faster than the cluster cannot eat all memory. In librdkafka they are
`queue.buffering.max.messages` (100000 by default) and
`queue.buffering.max.kbytes`. When either is reached, `produce()` raises
`BufferError` at once: confluent-kafka's `produce()` never blocks.

The Java client has the same limit as `buffer.memory`, and handles it
differently: `send()` blocks for up to `max.block.ms` waiting for room, then
throws. In Python you write that wait yourself. Room appears when the
background thread has sent records and their delivery reports have been
served, which happens inside `poll()`:

```python
while True:
    try:
        producer.produce(TOPIC, value=record)
        break
    except BufferError:
        producer.poll(0.1)   # serve reports, free room, then retry the same record
```

This is **backpressure**: the caller slows to the speed the cluster accepts,
instead of losing data or growing without bound. Bound the waiting if the
caller must not stall forever, and fail loudly when the bound is hit.

## Common traps

- **Catching and skipping.** Every `BufferError` swallowed is a record lost
  with no error anywhere else.
- **Retrying without polling.** A loop that calls `produce()` again
  immediately spins: nothing served the delivery reports, so nothing freed room.
- **Raising the limit as the fix.** A bigger queue hides the problem for
  longer and costs memory; bursts above the cluster's speed still fill it.

## Try it

The starter produces 20000 clicks through a queue limited to 1000 records and
skips a record whenever the queue is full. Make it wait for room and produce
every click exactly once.

### What to look for

On this lab the starter keeps about 1000 of the 20000 clicks. A correct version
prints no `queue full` lines, and a final JSON line counting how often the producer had to
wait, and 20000 records on the topic with no gaps in `seq`.
