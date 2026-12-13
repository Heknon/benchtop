---
title: Delivery reports, poll and flush
summary: Count which records the broker actually stored, from delivery reports, not from produce() returning.
kind: code
stage: happy
minutes: 8
concepts: [producer-delivery]
assumes: [Your first records]
sources:
  - target/confluent_kafka-2.16.2/src/confluent_kafka/cimpl.pyi
  - target/confluent_kafka-2.16.2/src/confluent_kafka/src/Producer.c
kafka:
  topics:
    - {name: events, partitions: 3}
runtime:
  timeout: 45
hints:
  - Compare the count your program printed with the number of records the run's panel shows on `events`.
  - "`produce()` accepts a function to call when the outcome of that record is known. When does the client get the chance to call it?"
checks:
  - id: stored
    type: records
    title: "`events` holds the 90 order events"
    topic: events
    count: 90
    pass: "`events` holds the 90 order events."
  - id: counted
    type: output
    title: Your counts match what the broker stored and refused
    json: {delivered: 90, failed: 10}
    pass: 'You counted 90 delivered and 10 failed, the same as the cluster: 90 on `events`, 10 refused for `audit-log`.'
  - id: reasons
    type: output
    title: Each failed record is reported with its error
    lines: 10
    line_regex: "TOPIC_AUTHORIZATION_FAILED"
    pass: The program reported each of the 10 refused records with `TOPIC_AUTHORIZATION_FAILED`.
  - id: clean
    type: exit
    title: The program exits cleanly
---

An order service writes 100 events in a loop and logs `"100 sent"`. Two days
later the audit team asks why none of their 10 events ever landed on
`audit-log`. The service never raised an exception and exited cleanly: the
broker refused all 10 audit records for missing permissions, yet the service
counted calls to `produce()` as deliveries.

The bug comes from assuming `produce()` sends a record to Kafka. It does not.
`Producer.produce()` in `confluent-kafka` only copies the record into
librdkafka's **local queue** in your process's memory and returns immediately,
before a single byte touches the network.

Behind the scenes, librdkafka runs a **background I/O thread** that groups
queued records into per-partition batches, sends them to each partition's
leader, and waits for the broker's reply. When the broker accepts or refuses a
batch, the background thread places a **delivery report** for each record onto
a completion queue:

```text
Your thread                 Background I/O thread
-----------                 ---------------------
produce() --> [local queue] --> batch --> broker leader
 returns                                       |
 immediately                                   v
on_delivery() <-- poll()/flush() <-- [delivery reports]
```

To learn what actually happened to each record, pass an `on_delivery(err, msg)`
callback to `produce()`. Librdkafka invokes it once per record:

- **Delivered (`err is None`):** the broker stored the record. `msg.topic()`,
  `msg.partition()`, and `msg.offset()` tell you exactly where it landed.
- **Failed (`err is not None`):** `err` is a `KafkaError` explaining why it was
  not stored, such as `TOPIC_AUTHORIZATION_FAILED` or `_MSG_TIMED_OUT`. Use
  `err.name()` to log a readable code.

The background C thread never runs Python callbacks directly. Your `on_delivery`
function executes *only* when your own thread calls `poll()` or `flush()`:

- **`poll(0)`** serves any delivery reports already waiting in the completion
  queue and returns immediately. Call it inside your produce loop so completed
  reports are processed promptly instead of piling up in memory.
- **`flush(timeout)`** blocks until every queued and in-flight record has
  received a delivery report (calling `on_delivery` along the way), or until
  `timeout` seconds elapse. It returns the number of records still undelivered.

```python
def on_delivery(err, msg):
    if err is not None:
        print("failed:", err.name())
    else:
        print("stored at", msg.topic(), msg.partition(), msg.offset())

producer.produce(topic, value=data, on_delivery=on_delivery)
producer.poll(0)        # drain ready reports during the loop
left = producer.flush(30)  # wait for the rest before exiting
```

> [!NOTE]
> `produce()` raises synchronously only for *local* problems (such as a full
> local queue or an invalid argument). Anything involving the network or the
> broker—authorization failures, timeouts, oversized batches—arrives only
> through `on_delivery`.

## Common traps

- **Counting `produce()` calls as deliveries.** A returning `produce()` proves
  only that the record fit into local RAM. Broker refusals and timeouts never
  raise from `produce()`, so your logs claim success while data is rejected.
- **Passing `on_delivery` without calling `poll()` or `flush()`.** Reports sit
  unserved in memory and your callback never runs, leaving counters at 0 and
  hiding every error until the queue fills or the process exits.
- **Ignoring `flush()`'s return value.** A non-zero return means the timeout
  expired while records were still queued or in flight; those records have no
  confirmed outcome yet.

## Try it

The starter routes 100 events: 90 orders to your `events` topic and 10 audit
events to `audit-log`, a topic your user is not authorized to write to.
Replace the naive counter with an `on_delivery` callback that counts delivered
and failed records from actual delivery reports, prints each failure's error
name, calls `poll(0)` in the loop, and prints the final JSON counts.

### What to look for

Ten failure lines naming `TOPIC_AUTHORIZATION_FAILED`, and a final JSON summary
with `delivered: 90`, `failed: 10`, and `still_queued: 0`—matching the 90
records visible on `events` in the run's panel.
