---
title: A record that cannot be read
summary: Send records your consumer cannot deserialize to a dead-letter topic, with the error and where they came from, and keep the partition moving.
kind: code
stage: failure
minutes: 9
concepts: [poison-pill, serialization]
assumes: [The poll loop]
sources:
  - target/confluent_kafka-2.16.2/src/confluent_kafka/deserializing_consumer.py
  - target/confluent_kafka-2.16.2/src/confluent_kafka/error.py
kafka:
  topics:
    - {name: orders, partitions: 1, seed: {file: _orders.jsonl}}
    - {name: orders-dlt, partitions: 1}
  groups: [payments]
runtime:
  timeout: 60
  restarts: 2
  restart_delay_s: 1
hints:
  - "Three of the 50 records are not JSON. What does `DeserializingConsumer.poll()` do when it meets one, and what does the exception carry?"
  - "`ValueDeserializationError` has a `kafka_message` attribute: the raw record, with its key, value, topic, partition and offset."
checks:
  - id: parked
    type: records
    title: The three unreadable records are in `orders-dlt`, each with an `error` header
    topic: orders-dlt
    count: 3
    unique: key
    headers: [error]
    pass: "`orders-dlt` holds the 3 unreadable records, each once, with an `error` header."
  - id: processed
    type: sink
    title: All 47 readable orders were processed, each once
    count: 47
    unique: order_id
  - id: moved-on
    type: group
    title: "`payments` committed to the end of `orders`"
    group: payments
    topic: orders
    committed: end
---

A partner integration sends a single malformed order with a truncated JSON
body. Your `payments` consumer tries to parse it, raises `JSONDecodeError`, and
crashes. Kubernetes restarts the pod. Because the consumer never committed past
that offset, it reads the exact same malformed record again and crashes again.
Every valid order sitting behind it on that partition is now stuck indefinitely.

One unreadable record has halted an entire partition: a **poison pill**.

## What happens when deserialization fails

`DeserializingConsumer` invokes your key and value deserializers inside
`poll()`. When a deserializer raises an exception, `poll()` does not return a
message—it raises `ValueDeserializationError` (or `KeyDeserializationError`)
directly:

```python
consumer = DeserializingConsumer(kafkalab.client_config(
    group_id=kafkalab.group("payments"),
    value_deserializer=lambda value, ctx: json.loads(value),
))
msg = consumer.poll(0.5)  # raises ValueDeserializationError
```

Those exception objects carry two crucial attributes:

- `e.kafka_message`: the raw Kafka `Message` (with the original `key()`,
  `value()` bytes, `topic()`, `partition()`, and `offset()`).
- `e.exception`: the underlying failure (for example, the `JSONDecodeError`).

When `poll()` raises, the client's local fetch position has already moved past
the bad record, but the group's **committed offset** has not. What happens next
depends entirely on how you handle the exception:

| Handling strategy | Runtime result |
|---|---|
| Let it crash | Restart reads the same committed offset and crashes forever—partition stalls |
| Catch, log, and `continue` | Partition moves on, but the bad record is silently lost with no way to replay |
| Park in a dead-letter topic and commit | Partition keeps moving; raw bytes and error context are saved for inspection |

```text
orders p0: [ok][BAD][ok][ok]
                 |
                 +-> orders-dlt (raw bytes + error header)
                 +-> commit past BAD, keep reading ->
```

## Parking bad records in a dead-letter topic

A **dead-letter topic (DLT)** is an ordinary Kafka topic dedicated to records
that could not be processed. When you catch `ValueDeserializationError`, write
the raw bytes unchanged to the DLT along with headers recording *why* it failed
and *where* it came from, flush the producer, and only then commit past the
bad record:

```python
except ValueDeserializationError as e:
    bad = e.kafka_message
    dlt.produce(
        kafkalab.topic("orders-dlt"),
        key=bad.key(),
        value=bad.value(),
        headers=[
            ("error", str(e.exception)),
            ("source", f"{bad.topic()}/{bad.partition()}/{bad.offset()}"),
        ],
    )
    dlt.flush(10)
    consumer.commit(message=bad, asynchronous=False)
```

Walk through why the order of those last two lines matters:

1. `dlt.flush(10)` guarantees the bad record is durably written to
   `orders-dlt` before you move on.
2. `consumer.commit(message=bad, asynchronous=False)` advances the group's
   committed offset to `bad.offset() + 1`, so a restart will never get stuck on
   the poison pill again.

Later, an engineer or repair job can inspect `orders-dlt`, fix the malformed
payloads, and republish them to `orders`.

> [!WARNING]
> Always flush the DLT producer *before* calling `consumer.commit(message=bad)`.
> If you commit first and the process crashes before the DLT write reaches the
> broker, the consumer skips past the bad record on restart and it is lost
> permanently.

## Common traps

- **Retrying a deserialization error.** Corrupt bytes will never magically
  become valid JSON on the second or tenth try—retrying them only wastes time
  and stalls the partition. Send deserialization failures straight to the DLT.
- **Catching, logging, and continuing without a DLT.** Logs rotate and are hard
  to replay; once the next good record commits past the bad offset, the
  original payload is effectively gone.
- **Forgetting to commit after parking.** If you write to `orders-dlt` and
  `continue` without committing `bad`, a crash before the next good record
  replays the poison pill and produces duplicate DLT entries.

## Try it

`orders` contains 50 records, three of which are invalid JSON. (If your program
crashes, the lab restarts it up to twice.)

Update the starter so that when `poll()` raises `ValueDeserializationError`,
your consumer writes the raw record to `orders-dlt` with an `error` header,
flushes the DLT producer, commits past the bad record, and continues processing
the remaining 47 valid orders.

### What to look for

Your run should park all 3 unreadable records in `orders-dlt` (each with an
`error` header), store all 47 valid orders once in the sink, and leave
`payments` committed at the end of `orders`.
