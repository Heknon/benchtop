---
title: One bad record stops the app
summary: Keep a Streams app running past records it cannot deserialize, and route each one to a dead letter queue with the reason attached.
kind: code
stage: failure
minutes: 9
concepts: [streams-errors]
assumes: [Your first topology]
sources:
  - target/kafka-4.3.2-src/streams/src/main/java/org/apache/kafka/streams/errors/DeserializationExceptionHandler.java
  - target/kafka-4.3.2-src/streams/src/main/java/org/apache/kafka/streams/StreamsConfig.java#ERRORS_DEAD_LETTER_QUEUE_TOPIC_NAME_CONFIG
kafka:
  topics:
    - name: payments
      partitions: 1
      seed:
        - {count: 15, key: "{['acme', 'globex', 'initech'][i % 3]}", value: {order_id: "o-{i}", amount_cents: "{1000 + 10 * i}"}}
        - {count: 3, key: legacy, value: "PAY;o-old-{i};1999"}
        - {count: 15, key: "{['acme', 'globex', 'initech'][i % 3]}", value: {order_id: "o-{i + 15}", amount_cents: "{2000 + 10 * i}"}}
    - {name: accepted-payments, partitions: 1}
    - {name: payments-dlq, partitions: 1}
runtime: {language: java, timeout: 60}
hints:
  - Read the exception in the output. Which step fails, and is the record's value at fault or the code?
  - "`StreamsConfig` has a setting that chooses what happens when a record cannot be deserialized; look at the handler classes in `org.apache.kafka.streams.errors`."
  - Skipping is half of it. A second setting makes the built-in handlers write the raw record somewhere.
checks:
  - id: still-running
    type: output
    title: The app is still RUNNING at the end
    regex: "state at the end: RUNNING"
    fail: "The app was not RUNNING at the end (see the state lines in the output)."
    pass: "The app ran to the end."
  - id: accepted
    type: compare
    title: Every valid payment reaches `accepted-payments`
    topic: payments
    where: {order_id: "~^o-\\d+$"}
    field: order_id
    other: accepted-payments
    fail: "The payments on `accepted-payments` are not the 30 valid payments on `payments`."
    pass: "All 30 valid payments reached `accepted-payments`."
  - id: dlq
    type: records
    title: The three bad records are on `payments-dlq`, with the reason
    topic: payments-dlq
    count: 3
    headers: [__streams.errors.exception, __streams.errors.offset]
    fail: "`payments-dlq` does not hold the 3 records that are not JSON."
    pass: "`payments-dlq` holds the 3 bad records, each with the exception and source offset in its headers."
---

A legacy billing system was pointed at `payments` and wrote three records in its own
format, `PAY;o-old-0;1999`, among the JSON. The payments app reads them with a JSON
serde, and its stream thread stops on the first one:

```text
stream thread died: org.apache.kafka.streams.errors.StreamsException:
  Deserialization exception handler is set to fail upon a deserialization error.
```

Restarting does not help: the app resumes from its last commit, reads the same record
and stops again. On a cluster with several instances, the task moves to the next
instance, which stops too.

## Handlers

Streams has an exception handler for each place a record can fail:

| Handler setting | Called when |
|---|---|
| `deserialization.exception.handler` | a source record's key or value cannot be deserialized |
| `processing.exception.handler` | your code in a processor throws |
| `production.exception.handler` | a record cannot be written to an output topic |

Each handler returns whether to **fail** (stop the thread, the default) or
**continue** (skip the record). The built-in classes are `LogAndFailExceptionHandler`
and `LogAndContinueExceptionHandler`, plus processing variants of both. Skipping keeps
the app alive, but a skipped record exists only as a log line and a
`dropped-records` metric.

## A dead letter queue

`errors.dead.letter.queue.topic.name` (KIP-1034) tells the built-in handlers to write
each failed record to a topic, its raw key and value unchanged, with headers that
say what went wrong: `__streams.errors.exception`, `__streams.errors.message`,
`__streams.errors.topic`, `__streams.errors.partition`, `__streams.errors.offset` and
the stack trace. Someone can then fix and replay those records. A custom handler you
write yourself ignores this setting and decides on its own.

```java
p.put(StreamsConfig.DESERIALIZATION_EXCEPTION_HANDLER_CLASS_CONFIG, ...);
p.put(StreamsConfig.ERRORS_DEAD_LETTER_QUEUE_TOPIC_NAME_CONFIG, System.getenv("TOPIC_PAYMENTS_DLQ"));
```

## Common traps

- Continuing without a dead letter queue. The app is healthy, and the three
  payments are gone, with nothing to replay them from.
- Setting the DLQ topic and keeping the fail handler. The bad record is written to the
  DLQ, and then the thread stops anyway.
- Catching the exception inside a `mapValues`. Deserialization happens before your
  code sees the record, so a try/catch there never runs.

## Try it

Make the app continue past records it cannot deserialize, and send them to
`payments-dlq`.

### What to look for

`state at the end: RUNNING`, 30 records on `accepted-payments` and 3 on
`payments-dlq`. The run's output also shows a warning per skipped record.
