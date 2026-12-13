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

A legacy billing system accidentally got pointed at `payments` and wrote three
semicolon-delimited records (`PAY;o-old-0;1999`) right into the middle of your JSON
stream. Your Kafka Streams app reads `payments` with a JSON serde, hits the first
poison record, and its stream thread immediately dies:

```text
stream thread died: StreamsException:
  Deserialization exception handler is set to fail
  upon a deserialization error.
```

Restarting the pod does nothing: the app resumes from its last committed offset, reads
the exact same poison record, and crashes again. In a multi-instance deployment, the
task rebalances to another pod, which crashes too—a classic **poison-pill outage**.

## Exception handlers at every stage

Kafka Streams provides three pluggable exception handlers corresponding to the three
places a record can fail:

| Handler config | Triggered when |
|---|---|
| `deserialization.exception.handler` | A source record's key or value bytes fail to deserialize |
| `processing.exception.handler` | Your topology code (e.g. `mapValues`, `filter`) throws |
| `production.exception.handler` | Writing an output record to Kafka fails |

Each handler decides whether to **fail** (stop the stream thread—the safe default) or
**continue** (skip the bad record and advance the offset). For deserialization errors,
Kafka Streams ships two built-in implementations in `org.apache.kafka.streams.errors`:
- `LogAndFailExceptionHandler` (default) — logs the error and stops the thread.
- `LogAndContinueExceptionHandler` — logs a warning, increments `dropped-records`, and
  continues processing the next record.

## Routing poison pills to a Dead Letter Queue (DLQ)

Simply skipping bad payments keeps the app alive, but silently drops financial data
into a log line. Starting in Kafka 4.x (KIP-1034), setting
`errors.dead.letter.queue.topic.name` instructs the built-in exception handlers to
forward every failed record—raw key and value bytes intact—to a **dead letter queue**
topic:

```text
payments -> [JSON serde] --ok---> accepted-payments
                 |
              (error)
                 v
           payments-dlq  (+ exception, offset, topic headers)
```

Kafka Streams automatically attaches diagnostic headers to each DLQ record:
`__streams.errors.exception`, `__streams.errors.message`, `__streams.errors.topic`,
`__streams.errors.partition`, `__streams.errors.offset`, and the stack trace. An
operator or automated job can inspect, fix, and replay them later without blocking
live traffic.

```java
p.put(
    StreamsConfig.DESERIALIZATION_EXCEPTION_HANDLER_CLASS_CONFIG,
    LogAndContinueExceptionHandler.class);
p.put(
    StreamsConfig.ERRORS_DEAD_LETTER_QUEUE_TOPIC_NAME_CONFIG,
    System.getenv("TOPIC_PAYMENTS_DLQ"));
```

> [!NOTE]
> `errors.dead.letter.queue.topic.name` applies to Kafka Streams' built-in exception
> handlers. If you write a custom `DeserializationExceptionHandler`, your handler
> returns the DLQ records explicitly via `Response.resume(deadLetterQueueRecords)`.

## Common traps

- **Continuing without a DLQ.** The app stays `RUNNING` and alerts stay green, while
  real customer payments quietly vanish with nothing to replay them from.
- **Setting the DLQ topic while keeping `LogAndFailExceptionHandler`.** The poison
  record is written to `payments-dlq`, and then the stream thread stops anyway.
- **Wrapping `mapValues` in `try/catch` to handle bad bytes.** Deserialization happens
  *before* any operator runs; a `try/catch` inside your topology never executes when a
  serde throws.

## Try it

Configure `App.java` so deserialization errors do not stop the app and every
unparseable record is routed to `payments-dlq`.

### What to look for

Stdout should end with `state at the end: RUNNING` alongside three warning lines for
the skipped records. In the cluster view, `accepted-payments` should hold all 30 valid
payments, and `payments-dlq` should hold the 3 legacy records with `__streams.errors.*`
headers attached.

