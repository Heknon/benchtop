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

A service writes 100 events and logs "100 sent". The audit team later asks
where their ten events are. The service never knew: it counted calls to
`produce()`, and a call that returns has only put the record in a queue.

`Producer.produce()` in confluent-kafka appends the record to librdkafka's
**local queue** and returns at once. A background thread batches queued
records and sends them to the partition leaders. Each record's outcome, stored
or failed, arrives later as a **delivery report**:

```text
produce() --> local queue --> [batch] --> leader --> answer
   returns now                                         |
                       your callback <-- poll()/flush()
```

You ask for reports by passing a callback, `on_delivery(err, msg)`. It is
called once per record: `err` is `None` and `msg.offset()` is set when the
broker stored it; otherwise `err` is a `KafkaError` such as
`TOPIC_AUTHORIZATION_FAILED` or `_MSG_TIMED_OUT`.

The callback does not run on the background thread. It runs inside your own
calls to `poll()` or `flush()`, the only moments the Python client hands
reports over:

- `poll(0)` serves whatever reports are ready and returns immediately. Call it
  in the produce loop, or reports (and their memory) pile up.
- `flush(timeout)` waits until every queued record has a report, serving them
  as they come, and returns how many are still queued when it gives up.

```python
def on_delivery(err, msg):
    if err is not None:
        print("failed:", err.name())

producer.produce(topic, value=data, on_delivery=on_delivery)
producer.poll(0)
```

## Common traps

- **Counting `produce()` calls.** It raises only for local problems (a full
  queue, an invalid argument); refusals by the broker, timeouts and
  authorization errors show up in reports only.
- **A callback that never runs.** Without `poll()` or `flush()` the reports
  are never served, and a counter in the callback stays at 0.
- **Ignoring `flush()`'s return value.** A non-zero result means records were
  still queued when it gave up; they have no report yet.

## Try it

The starter routes 100 events: 90 orders to your `events` topic and 10 audit
events to `audit-log`, a topic your run's user may not write to. Count
delivered and failed records from delivery reports, print each failure with
its error name, and print the counts as JSON.

### What to look for

Ten failure lines, all with the same error, and a final count that adds up to
100 and matches the topic in the run's panel.
