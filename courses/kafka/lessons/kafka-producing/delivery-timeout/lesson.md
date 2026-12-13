---
title: When delivery gives up
summary: Keep the records a producer gives up on during a broker slowdown, and replay them when it recovers.
kind: code
stage: failure
minutes: 10
concepts: [delivery-timeout, replication-acks]
assumes: [Delivery reports, poll and flush]
sources:
  - target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/clients/producer/ProducerConfig.java#DELIVERY_TIMEOUT_MS_CONFIG
  - target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/clients/producer/ProducerConfig.java#RETRIES_CONFIG
kafka:
  topics:
    - {name: events, partitions: 1}
  during:
    - {at_s: 3, quota: {producer_byte_rate: 200}, say: "the broker starts throttling your producer"}
    - {at_s: 10, quota: null, say: "the throttle is lifted"}
runtime:
  timeout: 90
hints:
  - Find the `seq` numbers in the failure lines, then look for them on the topic in the run's panel.
  - The client retried each of those records until the 2 s were up, then handed it back to you. Where does it go after the callback returns?
  - Keep the failed records somewhere that outlives the callback, then produce them again after the main loop.
checks:
  - id: none-lost
    type: records
    title: "Every event from 0 to 29 ends up on `events`"
    topic: events
    sequence: seq
    from: 0
    to: 29
    pass: "Every `seq` from 0 to 29 is on `events`, including the ones that timed out and were replayed."
  - id: saved
    type: sink
    title: The records that timed out were saved to the replay log
    count: {min: 1}
    unique: seq
    fail: The replay log (the sink) is empty, yet some deliveries failed during the throttle.
    pass: Every record that timed out was saved to the replay log once.
  - id: clean
    type: exit
    title: The program exits cleanly
---

An order service promises callers a decision within 2 seconds: either confirm
the event was accepted or raise an alarm. One afternoon the cluster slows down
under a brief quota throttle for 7 seconds. Alarms fire, the cluster recovers,
and everyone moves on—until reconciliation reveals a handful of events are
simply gone. The producer gave up on them after 2 seconds, reported the error,
and dropped them on the floor.

A Kafka producer retries transient failures automatically (`retries` defaults
to effectively unlimited). What actually stops the retrying is a clock, not a
retry counter. Two timeout settings work together:

- **`request.timeout.ms`** is how long the producer waits for a *single*
  produce request to get a response from the broker before treating that
  attempt as failed and scheduling a retry.
- **`delivery.timeout.ms`** (`message.timeout.ms` in librdkafka; 300,000 ms,
  five minutes, by default) is the *total* time budget a record may spend from
  `produce()` to a final delivery report—including time in the local queue,
  `linger.ms`, every send attempt, and every retry backoff.

```text
produce()  try 1     retry 1   retry 2     budget expires
   |------[req to]--[req to]--[req to]----|
   |<------- delivery.timeout.ms -------->|
                                          v
                              on_delivery(_MSG_TIMED_OUT)
```

When `delivery.timeout.ms` runs out, librdkafka evicts the record from its
local queue and hands it to your `on_delivery(err, msg)` callback with
`KafkaError._MSG_TIMED_OUT`. Once that callback returns, the producer has
forgotten the record completely. If your code only logs the error, that event
is lost forever.

How you handle this depends on what your service can afford:

1. **Wait longer when you can.** A generous `delivery.timeout.ms` (such as the
   5-minute default) lets the producer ride out short throttles and leader
   failovers on its own with zero extra code.
2. **Persist and replay when you cannot.** When a tight SLA forces a short
   timeout (like 2 s here), your `on_delivery` callback must save timed-out
   records to durable storage—a database table, a local write-ahead file, or
   an object store—so they can be re-produced once the cluster recovers:

```python
def on_delivery(err, msg):
    if err is not None and err.code() == KafkaError._MSG_TIMED_OUT:
        kafkalab.sink(json.loads(msg.value()))  # durable replay log
```

In this lab, `kafkalab.sink(row)` stands in for that durable replay store.

> [!WARNING]
> A `_MSG_TIMED_OUT` report does not guarantee the broker *never* stored the
> record—the broker may have written it while its acknowledgement was delayed
> past the timeout. Replaying timed-out records prevents data loss, but can
> introduce duplicates unless the producer or downstream consumer handles them.

## Common traps

- **Logging `_MSG_TIMED_OUT` and moving on.** After the delivery report fires,
  the producer will never retry that record again. A log line is not a replay
  mechanism.
- **Calling `produce()` immediately inside `on_delivery`.** If the broker is
  still throttled or overloaded, re-queuing right away creates a retry storm
  that times out again and piles extra load onto an unhealthy cluster.
- **Buffering failed records only in a Python list.** If the process crashes or
  restarts before the broker recovers, everything in memory is lost. Write to
  durable storage first, then replay.

## Try it

The lab throttles your producer to 200 bytes/s from second 3 to second 10 while
the starter sends 30 events (one every 0.4 s) with a 2 s `delivery.timeout.ms`.
Keep the 2 s timeout. In `on_delivery`, save each timed-out record to the
replay log with `kafkalab.sink(...)`, and once the main loop finishes, replay
those saved records until every event from `seq` 0 to 29 is confirmed on
`events`.

### What to look for

Several `_MSG_TIMED_OUT` lines during the 7-second throttle, those exact
records saved once each in the replay sink, a replay pass after the throttle
lifts, and all 30 `seq` values (0 through 29) present on `events`—possibly with
a duplicate or two if a late ack overlapped with the replay.
