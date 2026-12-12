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

A service writes events with a strict promise: confirm each within 2 s or
raise an alarm. One afternoon the cluster slows down for a few seconds. The
alarms fire, the cluster recovers, and a handful of events are simply missing:
the producer gave up on them and nobody kept them.

A producer retries failed sends on its own (`retries` defaults to effectively
unlimited). What bounds the retrying is time. `delivery.timeout.ms`
(`message.timeout.ms` in librdkafka; 300000, five minutes, by default) is the
total time a record may spend between `produce()` and a delivery report,
including every retry. When it runs out, the record is dropped from the queue
and its delivery report carries `_MSG_TIMED_OUT`.

```text
produce() send timeout retry timeout retry ... | gives up
   |------------- delivery.timeout.ms ---------|
                                               v
                                  report: _MSG_TIMED_OUT
```

`request.timeout.ms` is the wait for one request; `delivery.timeout.ms` the
whole budget. After the report, the record exists only in what your callback
did with it. A record that timed out may even have been stored, if the broker
wrote it but its answer came too late, so a replay can create a duplicate.

On this lab, a 7-second throttle of 200 bytes/s with ~200-byte records made a
2 s delivery timeout fail 4 to 6 of the 30 records in each run, while a 45 s timeout lost
none. A long timeout is the simplest protection; when the service cannot wait
that long, it has to keep what timed out:

```python
def on_delivery(err, msg):
    if err is not None and err.code() == KafkaError._MSG_TIMED_OUT:
        kafkalab.sink(json.loads(msg.value()))   # durable replay log
```

`kafkalab.sink(row)` stands in for a durable store here: a table or a file on a
volume, something that survives a crash of the process.

## Common traps

- **Printing the error and moving on.** The record is gone; the log line is
  the only trace.
- **Retrying inside the callback with `produce()` at once.** The broker is
  still slow; the retry times out again, and each attempt adds load.
- **Keeping failed records only in memory.** A crash before the replay loses
  them anyway.

## Try it

The lab throttles your user to 200 bytes/s from second 3 to second 10 while the
starter produces 30 events, one every 0.4 s. Keep the 2 s delivery timeout.
Save each record that times out to the replay log, and replay the saved records
once the main loop has finished, until every event is on the topic.

### What to look for

A few `_MSG_TIMED_OUT` lines during the throttle, a replay of exactly those
records, and all 30 `seq` values on the topic, possibly with a duplicate or two.
